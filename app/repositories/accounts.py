from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant, Worker


class WorkerRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def authenticate_record(self, tenant_slug: str, email: str) -> Worker | None:
        result = await self.session.scalars(
            select(Worker)
            .join(Tenant, Tenant.id == Worker.tenant_id)
            .where(
                Tenant.slug == tenant_slug,
                Worker.email == email,
                Worker.active.is_(True),
            )
        )
        return result.one_or_none()

    async def active_identity(self, tenant_id: UUID, worker_id: UUID) -> Worker | None:
        result = await self.session.scalars(
            select(Worker).where(
                Worker.tenant_id == tenant_id,
                Worker.id == worker_id,
                Worker.active.is_(True),
            )
        )
        return result.one_or_none()
