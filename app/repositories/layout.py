from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Location, Warehouse, Zone
from app.schemas.layout import LocationCreate


class LayoutRepository:
    def __init__(self, session: AsyncSession, tenant_id: UUID) -> None:
        self.session = session
        self.tenant_id = tenant_id

    async def warehouses(self) -> list[Warehouse]:
        rows = await self.session.scalars(
            select(Warehouse)
            .where(Warehouse.tenant_id == self.tenant_id)
            .order_by(Warehouse.code)
        )
        return list(rows)

    async def warehouse(self, warehouse_id: UUID) -> Warehouse | None:
        rows = await self.session.scalars(
            select(Warehouse).where(
                Warehouse.tenant_id == self.tenant_id, Warehouse.id == warehouse_id
            )
        )
        return rows.one_or_none()

    async def zones(self, warehouse_id: UUID) -> list[Zone]:
        rows = await self.session.scalars(
            select(Zone)
            .where(Zone.tenant_id == self.tenant_id, Zone.warehouse_id == warehouse_id)
            .order_by(Zone.code)
        )
        return list(rows)

    async def zone(self, warehouse_id: UUID, zone_id: UUID) -> Zone | None:
        rows = await self.session.scalars(
            select(Zone).where(
                Zone.tenant_id == self.tenant_id,
                Zone.warehouse_id == warehouse_id,
                Zone.id == zone_id,
            )
        )
        return rows.one_or_none()

    async def locations(self, warehouse_id: UUID) -> list[Location]:
        rows = await self.session.scalars(
            select(Location)
            .where(
                Location.tenant_id == self.tenant_id,
                Location.warehouse_id == warehouse_id,
            )
            .order_by(Location.code)
        )
        return list(rows)

    async def create_location(
        self,
        warehouse_id: UUID,
        zone_id: UUID,
        values: LocationCreate,
        worker_id: UUID,
    ) -> Location | None:
        rows = await self.session.scalars(
            insert(Location)
            .values(
                tenant_id=self.tenant_id,
                warehouse_id=warehouse_id,
                zone_id=zone_id,
                code=values.code,
                x=values.x,
                y=values.y,
                level=values.level,
            )
            .on_conflict_do_nothing(
                index_elements=["tenant_id", "warehouse_id", "code"]
            )
            .returning(Location)
        )
        location = rows.one_or_none()
        if location is not None:
            self.session.add(
                AuditLog(
                    tenant_id=self.tenant_id,
                    worker_id=worker_id,
                    action="location.created",
                    entity_type="location",
                    entity_id=location.id,
                    details={"code": location.code},
                )
            )
        return location
