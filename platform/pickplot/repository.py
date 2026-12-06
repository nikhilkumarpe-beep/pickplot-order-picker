from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from pickplot.db import TenantRow, WarehouseRow
from pickplot.domain import Model, Warehouse


def digest(key: str) -> bytes:
    return sha256(key.encode()).digest()


class WarehouseSummary(Model):
    id: UUID
    revision: int
    name: str


class WarehouseRecord(Model):
    id: UUID
    revision: int
    config: Warehouse


def record(row: WarehouseRow) -> WarehouseRecord:
    return WarehouseRecord(
        id=row.id, revision=row.revision, config=Warehouse.model_validate(row.config)
    )


class TenantRepository:
    def __init__(self, database: AsyncSession) -> None:
        self.database = database

    async def identify(self, key: str) -> UUID | None:
        value = await self.database.scalar(
            select(TenantRow.id).where(TenantRow.key_digest == digest(key))
        )

        return value if isinstance(value, UUID) else None

    def create(self, name: str, key: str) -> None:
        self.database.add(TenantRow(id=uuid4(), name=name, key_digest=digest(key)))


class WarehouseRepository:
    def __init__(self, database: AsyncSession, tenant_id: UUID) -> None:
        self.database = database
        self.tenant_id = tenant_id

    async def list(self) -> list[WarehouseSummary]:
        name = WarehouseRow.config["name"].astext
        query = (
            select(WarehouseRow.id, WarehouseRow.revision, name)
            .where(WarehouseRow.tenant_id == self.tenant_id)
            .order_by(name, WarehouseRow.id)
        )
        rows = await self.database.execute(query)
        return [
            WarehouseSummary(id=identifier, revision=revision, name=label)
            for identifier, revision, label in rows.tuples()
        ]

    async def read(self, identifier: UUID) -> WarehouseRecord | None:
        row = await self.database.get(WarehouseRow, (self.tenant_id, identifier))
        return record(row) if row else None

    async def create(self, config: Warehouse) -> WarehouseRecord:
        row = WarehouseRow(
            tenant_id=self.tenant_id, id=uuid4(), revision=1, config=config.model_dump()
        )
        self.database.add(row)
        await self.database.flush()
        return record(row)

    async def update(
        self, identifier: UUID, revision: int, config: Warehouse
    ) -> WarehouseRecord | None:
        statement = (
            update(WarehouseRow)
            .where(
                WarehouseRow.tenant_id == self.tenant_id,
                WarehouseRow.id == identifier,
                WarehouseRow.revision == revision,
            )
            .values(config=config.model_dump(), revision=WarehouseRow.revision + 1)
            .returning(WarehouseRow)
        )
        row = (await self.database.scalars(statement)).one_or_none()
        return record(row) if row else None
