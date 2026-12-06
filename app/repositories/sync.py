from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SyncReceipt
from app.schemas.auth import Identity


class SyncRepository:
    def __init__(self, session: AsyncSession, worker: Identity) -> None:
        self.session = session
        self.worker = worker

    async def start(self, event_id: UUID, checksum: str) -> tuple[SyncReceipt, bool]:
        query = (
            insert(SyncReceipt)
            .values(
                tenant_id=self.worker.tenant_id,
                worker_id=self.worker.id,
                event_id=event_id,
                checksum=checksum,
            )
            .on_conflict_do_nothing(
                index_elements=["tenant_id", "worker_id", "event_id"]
            )
            .returning(SyncReceipt)
        )
        row = (await self.session.scalars(query)).one_or_none()
        if row is not None:
            return row, True
        existing = (
            await self.session.scalars(
                select(SyncReceipt).where(
                    SyncReceipt.tenant_id == self.worker.tenant_id,
                    SyncReceipt.worker_id == self.worker.id,
                    SyncReceipt.event_id == event_id,
                )
            )
        ).one()
        return existing, False
