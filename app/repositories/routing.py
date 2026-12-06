from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Location, Task


class RouteRepository:
    def __init__(self, session: AsyncSession, tenant_id: UUID) -> None:
        self.session = session
        self.tenant_id = tenant_id

    async def group_locations(
        self,
        warehouse_id: UUID,
        group_id: UUID,
        worker_id: UUID | None,
    ) -> list[str]:
        query = (
            select(Location.code)
            .join(
                Task,
                (Task.tenant_id == Location.tenant_id)
                & (Task.warehouse_id == Location.warehouse_id)
                & (Task.location_id == Location.id),
            )
            .where(
                Task.tenant_id == self.tenant_id,
                Task.warehouse_id == warehouse_id,
                Task.pick_group_id == group_id,
                Task.status.in_(("assigned", "queued")),
            )
        )
        if worker_id is not None:
            query = query.where(Task.worker_id == worker_id, Task.status == "assigned")
        return list(
            await self.session.scalars(query.distinct().order_by(Location.code))
        )
