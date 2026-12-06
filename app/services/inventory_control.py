from datetime import UTC, date, datetime
from uuid import UUID

from app.models import Inventory, Warehouse
from app.repositories.inventory_control import InventoryRepository
from app.schemas.inventory_control import Adjustment, Policies, StockState
from app.services.errors import Conflict, InvalidConfiguration, MissingResource
from app.services.picking import PickingService


def eligible(row: Inventory, day: date) -> bool:
    return row.expires_on is None or row.expires_on >= day


def saved_policies(warehouse: Warehouse) -> Policies:
    return Policies.model_validate({"policies": warehouse.rules.get("min_max", [])})


class InventoryService:
    def __init__(self, repository: InventoryRepository) -> None:
        self.repo = repository
        self.picking = PickingService(repository)

    async def adjust(self, data: Adjustment, worker: UUID) -> StockState:
        warehouse = await self.picking.warehouse(lock=True)
        locations = await self.repo.locations({data.location})
        skus = await self.repo.skus({data.sku})
        if data.location not in locations or data.sku not in skus:
            raise MissingResource("SKU or warehouse location not found.")
        stock = await self.repo.open_stock(
            skus[data.sku],
            locations[data.location],
            data.lot,
            data.expires_on,
            datetime.now(UTC),
        )
        if data.expires_on is not None and stock.expires_on != data.expires_on:
            raise Conflict("The existing lot has different expiry metadata.")
        before = stock.on_hand
        if before + data.delta < stock.reserved:
            raise Conflict(
                "Adjustment would reduce on-hand stock below the reserved quantity."
            )
        stock.on_hand += data.delta
        self.repo.audit(
            worker,
            "inventory.adjusted",
            "inventory",
            stock.id,
            {
                "warehouse_id": str(warehouse.id),
                "location": data.location,
                "sku": data.sku,
                "lot": stock.lot,
                "expires_on": stock.expires_on.isoformat()
                if stock.expires_on
                else None,
                "before": before,
                "after": stock.on_hand,
                "reserved": stock.reserved,
                "delta": data.delta,
                "reason": data.reason.strip(),
            },
        )
        return self.state(stock, data.location, data.sku)

    @staticmethod
    def state(stock: Inventory, location: str, sku: str) -> StockState:
        return StockState(
            id=stock.id,
            sku=sku,
            location=location,
            lot=stock.lot,
            expires_on=stock.expires_on,
            on_hand=stock.on_hand,
            reserved=stock.reserved,
        )

    async def store_policies(self, values: Policies, worker: UUID) -> Policies:
        warehouse = await self.picking.warehouse(lock=True)
        locations = await self.repo.locations(
            {
                code
                for policy in values.policies
                for code in (policy.source, policy.target)
            }
        )
        skus = await self.repo.skus({policy.sku for policy in values.policies})
        keys: set[tuple[str, str]] = set()
        for policy in values.policies:
            key = (policy.sku, policy.target)
            if (
                key in keys
                or policy.source not in locations
                or policy.target not in locations
                or policy.sku not in skus
            ):
                raise InvalidConfiguration(
                    "Each policy needs known bins and SKU, with a unique SKU and target."
                )
            keys.add(key)
        if await self.repo.pending():
            raise Conflict(
                "Complete or cancel open replenishments before replacing min/max policies."
            )
        warehouse.rules = warehouse.rules | {
            "min_max": values.model_dump(mode="json")["policies"]
        }
        self.repo.audit(
            worker,
            "replenishment.configured",
            "warehouse",
            warehouse.id,
            {"policies": len(values.policies)},
        )
        return values

    async def plan(self) -> int:
        warehouse = await self.picking.warehouse(lock=True)
        policies = saved_policies(warehouse).policies
        bins = await self.repo.locations(
            {code for policy in policies for code in (policy.source, policy.target)}
        )
        skus = await self.repo.skus({policy.sku for policy in policies})
        today = datetime.now(UTC).date()
        created = 0
        for policy in policies:
            if (
                policy.source not in bins
                or policy.target not in bins
                or policy.sku not in skus
            ):
                continue
            source, target, sku = (
                bins[policy.source],
                bins[policy.target],
                skus[policy.sku],
            )
            stock = await self.repo.bins(sku, {source, target})
            target_units = sum(
                row.on_hand
                for row in stock
                if row.location_id == target and eligible(row, today)
            )
            available = sum(
                row.on_hand - row.reserved
                for row in stock
                if row.location_id == source and eligible(row, today)
            )
            quantity = min(available, policy.maximum - target_units)
            if target_units <= policy.minimum and quantity > 0:
                created += int(
                    await self.repo.create_replenishment(
                        policy, source, target, sku, quantity
                    )
                )
        return created

    async def complete(self, identifier: UUID, worker: UUID, cancel: bool) -> None:
        warehouse = await self.picking.warehouse(lock=True)
        entries = await self.repo.pending(identifier)
        if not entries:
            raise MissingResource("Open replenishment not found.")
        job = entries[0]
        transfers = (
            []
            if cancel
            else await self._transfer(
                warehouse, job.source_id, job.target_id, job.sku_id, job.quantity
            )
        )
        job.closed_at = datetime.now(UTC)
        self.repo.audit(
            worker,
            "replenishment.cancelled" if cancel else "replenishment.completed",
            "replenishment",
            job.id,
            {
                "warehouse_id": str(warehouse.id),
                "quantity": job.quantity,
                "lots": transfers,
            },
        )

    async def _transfer(
        self, warehouse: Warehouse, source: UUID, target: UUID, sku: UUID, quantity: int
    ) -> list[dict[str, object]]:
        policies = saved_policies(warehouse).policies
        locations = await self.repo.locations(
            {code for policy in policies for code in (policy.source, policy.target)}
        )
        skus = await self.repo.skus({policy.sku for policy in policies})
        policy = next(
            (
                policy
                for policy in policies
                if locations.get(policy.source) == source
                and locations.get(policy.target) == target
                and skus.get(policy.sku) == sku
            ),
            None,
        )
        if policy is None:
            raise Conflict("Replenishment policy is no longer active.")
        rows = await self.repo.bins(sku, {source, target})
        day = datetime.now(UTC).date()
        sources = [
            row for row in rows if row.location_id == source and eligible(row, day)
        ]
        rotation = warehouse.rules.get("rotation")
        sources.sort(
            key=lambda row: (
                (row.expires_on or date.max) if rotation == "fefo" else date.max,
                row.received_at,
                row.id,
            )
        )
        target_units = sum(
            row.on_hand
            for row in rows
            if row.location_id == target and eligible(row, day)
        )
        if (
            target_units + quantity > policy.maximum
            or sum(row.on_hand - row.reserved for row in sources) < quantity
        ):
            raise Conflict(
                "Stock changed. Cancel this task and recalculate replenishment."
            )
        transferred: list[dict[str, object]] = []
        for row in sources:
            amount = min(quantity, row.on_hand - row.reserved)
            if not amount:
                continue
            destination = await self.repo.open_stock(
                sku, target, row.lot, row.expires_on, row.received_at
            )
            if destination.expires_on != row.expires_on:
                raise Conflict(
                    "The same lot has conflicting expiry metadata between bins."
                )
            transferred.append(
                {
                    "lot": row.lot,
                    "quantity": amount,
                    "source_before": row.on_hand,
                    "target_before": destination.on_hand,
                    "source_stock": str(row.id),
                    "target_stock": str(destination.id),
                }
            )
            row.on_hand -= amount
            destination.on_hand += amount
            destination.received_at = min(destination.received_at, row.received_at)
            quantity -= amount
            if not quantity:
                break
        return transferred
