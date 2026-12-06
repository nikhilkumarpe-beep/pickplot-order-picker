from __future__ import annotations

import os
from collections.abc import AsyncIterator
from uuid import UUID

from sqlalchemy import URL, CheckConstraint, ForeignKey, LargeBinary, Text, make_url
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class TenantRow(Base):
    __tablename__ = "tenants"
    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    key_digest: Mapped[bytes] = mapped_column(LargeBinary, unique=True)


class WarehouseRow(Base):
    __tablename__ = "warehouses"
    __table_args__ = (
        CheckConstraint("revision > 0", name="warehouses_revision_check"),
    )
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    revision: Mapped[int]
    config: Mapped[dict[str, object]] = mapped_column(JSONB)


def database_url() -> URL:
    configured = os.environ.get("DATABASE_URL")
    if configured:
        return make_url(configured).set(drivername="postgresql+asyncpg")
    return URL.create(
        "postgresql+asyncpg",
        username=os.environ.get("PGUSER"),
        password=os.environ.get("PGPASSWORD"),
        host=os.environ.get("PGHOST", "localhost"),
        port=int(os.environ.get("PGPORT", "5432")),
        database=os.environ.get("PGDATABASE"),
    )


engine = create_async_engine(
    database_url(), pool_pre_ping=True, connect_args={"timeout": 4}
)
sessions = async_sessionmaker(engine, expire_on_commit=False)


async def session() -> AsyncIterator[AsyncSession]:
    async with sessions() as database, database.begin():
        yield database
