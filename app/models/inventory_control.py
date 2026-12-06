from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantOwned


class Replenishment(TenantOwned, Base):
    __tablename__ = "replenishments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"], ["warehouses.tenant_id", "warehouses.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id", "source_id"],
            ["locations.tenant_id", "locations.warehouse_id", "locations.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id", "target_id"],
            ["locations.tenant_id", "locations.warehouse_id", "locations.id"],
        ),
        ForeignKeyConstraint(["tenant_id", "sku_id"], ["skus.tenant_id", "skus.id"]),
        Index(
            "ix_replenishments_pending",
            "tenant_id",
            "warehouse_id",
            "target_id",
            "sku_id",
            unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
        CheckConstraint("quantity > 0 AND source_id <> target_id", name="movement"),
    )
    warehouse_id: Mapped[UUID]
    source_id: Mapped[UUID]
    target_id: Mapped[UUID]
    sku_id: Mapped[UUID]
    quantity: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StockCount(TenantOwned, Base):
    __tablename__ = "stock_counts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id", "task_id"],
            ["tasks.tenant_id", "tasks.warehouse_id", "tasks.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "stock_id"], ["inventory.tenant_id", "inventory.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "worker_id"], ["workers.tenant_id", "workers.id"]
        ),
        UniqueConstraint("tenant_id", "warehouse_id", "task_id"),
        CheckConstraint("counted >= 0 AND expected >= 0", name="quantity"),
    )
    warehouse_id: Mapped[UUID]
    task_id: Mapped[UUID]
    stock_id: Mapped[UUID]
    worker_id: Mapped[UUID]
    expected: Mapped[int]
    counted: Mapped[int]
    counted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SlottingSnapshot(TenantOwned, Base):
    __tablename__ = "slotting_snapshots"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"], ["warehouses.tenant_id", "warehouses.id"]
        ),
        UniqueConstraint("tenant_id", "warehouse_id"),
    )
    warehouse_id: Mapped[UUID]
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recommendations: Mapped[list[dict[str, object]]] = mapped_column(JSONB)
