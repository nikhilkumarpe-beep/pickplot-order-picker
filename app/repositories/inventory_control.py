from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.models import (
    SKU,
    AuditLog,
    Inventory,
    Location,
    Replenishment,
    SlottingSnapshot,
    StockCount,
)
from app.repositories.picking import PickingRepository
from app.schemas.inventory_control import MinMax


class InventoryRepository(PickingRepository):
    async def locations(self, codes: set[str]) -> dict[str, UUID]:
        rows = await self.session.execute(
            select(Location.code, Location.id).where(
                Location.tenant_id == self.tenant_id,
                Location.warehouse_id == self.warehouse_id,
                Location.code.in_(codes),
            )
        )
        return {code: identifier for code, identifier in rows.tuples()}

    async def bins(self, sku: UUID, locations: set[UUID]) -> list[Inventory]:
        rows = await self.session.scalars(
            select(Inventory)
            .where(
                Inventory.tenant_id == self.tenant_id,
                Inventory.sku_id == sku,
                Inventory.location_id.in_(locations),
            )
            .order_by(Inventory.id)
            .with_for_update(of=Inventory)
        )
        return list(rows)

    async def open_stock(
        self,
        sku: UUID,
        location: UUID,
        lot: str | None,
        expires_on: date | None,
        received_at: datetime,
    ) -> Inventory:
        query = (
            insert(Inventory)
            .values(
                id=uuid4(),
                tenant_id=self.tenant_id,
                sku_id=sku,
                location_id=location,
                lot=lot,
                expires_on=expires_on,
                received_at=received_at,
                on_hand=0,
                reserved=0,
            )
            .on_conflict_do_nothing(
                index_elements=["tenant_id", "location_id", "sku_id", "lot"]
            )
        )
        await self.session.execute(query)
        rows = await self.session.scalars(
            select(Inventory)
            .where(
                Inventory.tenant_id == self.tenant_id,
                Inventory.sku_id == sku,
                Inventory.location_id == location,
                Inventory.lot.is_not_distinct_from(lot),
            )
            .with_for_update(of=Inventory)
        )
        return rows.one()

    async def pending(self, identifier: UUID | None = None) -> list[Replenishment]:
        query = select(Replenishment).where(
            Replenishment.tenant_id == self.tenant_id,
            Replenishment.warehouse_id == self.warehouse_id,
            Replenishment.closed_at.is_(None),
        )
        if identifier is not None:
            query = query.where(Replenishment.id == identifier).with_for_update()
        else:
            query = query.order_by(Replenishment.created_at, Replenishment.id).limit(
                200
            )
        return list(await self.session.scalars(query))

    async def create_replenishment(
        self, policy: MinMax, source: UUID, target: UUID, sku: UUID, quantity: int
    ) -> bool:
        result = await self.session.scalar(
            insert(Replenishment)
            .values(
                id=uuid4(),
                tenant_id=self.tenant_id,
                warehouse_id=self.warehouse_id,
                source_id=source,
                target_id=target,
                sku_id=sku,
                quantity=min(quantity, policy.maximum),
            )
            .on_conflict_do_nothing(
                index_elements=["tenant_id", "warehouse_id", "target_id", "sku_id"],
                index_where=Replenishment.closed_at.is_(None),
            )
            .returning(Replenishment.id)
        )
        return result is not None

    async def counts(self) -> list[StockCount]:
        return list(
            await self.session.scalars(
                select(StockCount)
                .where(
                    StockCount.tenant_id == self.tenant_id,
                    StockCount.warehouse_id == self.warehouse_id,
                )
                .order_by(StockCount.counted_at.desc())
                .limit(200)
            )
        )

    async def adjustment_log(self) -> list[AuditLog]:
        return list(
            await self.session.scalars(
                select(AuditLog)
                .where(
                    AuditLog.tenant_id == self.tenant_id,
                    AuditLog.action == "inventory.adjusted",
                    AuditLog.details["warehouse_id"].as_string()
                    == str(self.warehouse_id),
                )
                .order_by(AuditLog.occurred_at.desc())
                .limit(200)
            )
        )

    async def stock(self) -> list[tuple[Inventory, str, str]]:
        query = (
            select(Inventory, Location.code, SKU.code)
            .join(
                Location,
                (Location.tenant_id == Inventory.tenant_id)
                & (Location.id == Inventory.location_id),
            )
            .join(
                SKU,
                (SKU.tenant_id == Inventory.tenant_id) & (SKU.id == Inventory.sku_id),
            )
            .where(
                Inventory.tenant_id == self.tenant_id,
                Location.warehouse_id == self.warehouse_id,
            )
            .order_by(Location.code, SKU.code, Inventory.lot)
            .limit(500)
        )
        return [
            (row, location, sku)
            for row, location, sku in (await self.session.execute(query)).tuples()
        ]

    async def latest_slotting(self) -> SlottingSnapshot | None:
        rows = await self.session.scalars(
            select(SlottingSnapshot).where(
                SlottingSnapshot.tenant_id == self.tenant_id,
                SlottingSnapshot.warehouse_id == self.warehouse_id,
            )
        )
        return rows.one_or_none()
