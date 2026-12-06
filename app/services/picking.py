import json
from collections import defaultdict, deque
from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.models import Inventory, Warehouse
from app.repositories.picking import PickingRepository
from app.schemas.picking import (
    Claim,
    ClaimedTask,
    IncomingOrders,
    IngestionResult,
    PickingConfiguration,
    StrategyName,
)
from app.services.errors import Conflict, InvalidConfiguration, MissingResource
from app.services.strategies import BatchPicking, DiscretePicking, PickingStrategy


@dataclass(frozen=True)
class Allocation:
    line_id: UUID
    location_id: UUID
    quantity: int


def warehouse_configuration(warehouse: Warehouse) -> PickingConfiguration:
    try:
        config: dict[str, object] = {
            "strategy": warehouse.picking_strategy,
            "manual_release": warehouse.rules.get("manual_release", False),
            "sla_risk_minutes": warehouse.rules.get("sla_risk_minutes", 60),
        }
        if warehouse.picking_strategy == "batch":
            config["max_orders_per_batch"] = warehouse.rules.get("max_orders_per_batch")
            config["cart_capacity_units"] = warehouse.rules.get("cart_capacity_units")
        return PickingConfiguration.model_validate(config)
    except ValidationError:
        raise InvalidConfiguration(
            "Configure this warehouse for discrete or batch picking before ingesting orders."
        ) from None


def strategy_for(config: PickingConfiguration) -> PickingStrategy:
    if config.strategy == "discrete":
        return DiscretePicking()
    if config.max_orders_per_batch is None:
        raise InvalidConfiguration("Batch picking requires max_orders_per_batch.")
    return BatchPicking(config.max_orders_per_batch, config.cart_capacity_units)


def reserve(
    stock: deque[Inventory], line_id: UUID, quantity: int, code: str
) -> list[Allocation]:
    allocations = []
    missing = quantity
    while missing and stock:
        row = stock[0]
        take = min(missing, row.on_hand - row.reserved)
        if take:
            row.reserved += take
            allocations.append(Allocation(line_id, row.location_id, take))
            missing -= take
        if row.reserved == row.on_hand:
            stock.popleft()
    if missing:
        raise Conflict(
            f"Insufficient available stock for SKU {code}. Missing {missing} units."
        )
    return allocations


class PickingService:
    def __init__(self, repository: PickingRepository) -> None:
        self.repository = repository

    async def warehouse(self, *, lock: bool = False) -> Warehouse:
        row = await self.repository.warehouse(lock=lock)
        if row is None:
            raise MissingResource("Warehouse not found.")
        return row

    async def configure(
        self, values: PickingConfiguration, worker_id: UUID
    ) -> PickingConfiguration:
        row = await self.warehouse(lock=True)
        self.repository.configure(row, values)
        self.repository.audit(
            worker_id,
            "picking.configured",
            "warehouse",
            row.id,
            {"strategy": values.strategy},
        )
        return values

    async def ingest(
        self, payload: IncomingOrders, key: str, worker_id: UUID
    ) -> IngestionResult:
        warehouse = await self.warehouse()
        checksum = sha256(
            json.dumps(
                payload.model_dump(mode="json", exclude_defaults=True),
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        receipt, created = await self.repository.start_receipt(key, checksum)
        if not created:
            if receipt.request_hash != checksum:
                raise Conflict(
                    "This idempotency key was already used with a different payload."
                )
            if receipt.result is None:
                raise Conflict("This idempotency key has no completed result.")
            return IngestionResult.model_validate(receipt.result)

        configuration = warehouse_configuration(warehouse)
        planned = strategy_for(configuration).groups(payload.orders)
        maximum = warehouse.rules.get("max_order_lines")
        if (
            type(maximum) is int
            and maximum > 0
            and any(len(order.lines) > maximum for order in payload.orders)
        ):
            raise InvalidConfiguration(
                f"This warehouse permits at most {maximum} lines per order."
            )

        codes = {line.sku for order in payload.orders for line in order.lines}
        skus = await self.repository.skus(codes)
        unknown = sorted(codes - skus.keys())
        if unknown:
            raise InvalidConfiguration("Unknown SKU: " + unknown[0])
        stock: defaultdict[UUID, deque[Inventory]] = defaultdict(deque)
        for row in await self.repository.lock_stock(set(skus.values())):
            stock[row.sku_id].append(row)

        allocated: dict[str, list[Allocation]] = {}
        order_ids = []
        for incoming in sorted(payload.orders, key=lambda order: order.external_ref):
            order = await self.repository.create_order(incoming)
            if order is None:
                raise Conflict(
                    f"Order reference {incoming.external_ref} already exists."
                )
            order_ids.append(order.id)
            parts = []
            for line in incoming.lines:
                sku_id, line_id = skus[line.sku], uuid4()
                parts.extend(reserve(stock[sku_id], line_id, line.quantity, line.sku))
                self.repository.add_line(order.id, sku_id, line.quantity, line_id)
            allocated[incoming.external_ref] = parts
        await self.repository.flush()

        group_ids = []
        task_count = 0
        for orders in planned:
            group_id = uuid4()
            allocations = [
                part for order in orders for part in allocated[order.external_ref]
            ]
            self.repository.add_group(
                group_id,
                configuration.strategy,
                len(allocations),
                configuration.manual_release,
            )
            for part in allocations:
                self.repository.add_task(
                    group_id, part.line_id, part.location_id, part.quantity
                )
            group_ids.append(group_id)
            task_count += len(allocations)
        result = IngestionResult(
            order_ids=order_ids, group_ids=group_ids, task_count=task_count
        )
        receipt.result = result.model_dump(mode="json")
        self.repository.audit(
            worker_id,
            "orders.ingested",
            "warehouse",
            warehouse.id,
            {
                "orders": len(order_ids),
                "groups": len(group_ids),
                "tasks": task_count,
            },
        )
        return result

    async def claim(self, worker_id: UUID) -> Claim | None:
        await self.warehouse()
        group = await self.repository.next_group()
        if group is None:
            return None
        tasks = await self.repository.lock_tasks(group.id)
        if len(tasks) != group.task_count:
            raise Conflict(
                "This pick group could not be claimed in full. Retry the request."
            )
        strategy: StrategyName = "discrete" if group.strategy == "discrete" else "batch"
        self.repository.claim(group, [task.row for task in tasks], worker_id)
        return Claim(
            group_id=group.id,
            strategy=strategy,
            tasks=[
                ClaimedTask(
                    id=task.row.id,
                    order_line_id=task.row.order_line_id,
                    location_id=task.row.location_id,
                    quantity=task.row.quantity,
                    sku=task.sku,
                    location_code=task.location_code,
                    order_ref=task.order_ref,
                )
                for task in tasks
            ],
        )
