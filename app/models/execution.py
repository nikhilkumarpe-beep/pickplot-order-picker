from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantOwned


class PickOutcome(TenantOwned, Base):
    __tablename__ = "pick_outcomes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "warehouse_id", "task_id"),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id", "task_id"],
            ["tasks.tenant_id", "tasks.warehouse_id", "tasks.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "worker_id"], ["workers.tenant_id", "workers.id"]
        ),
        ForeignKeyConstraint(["tenant_id", "sku_id"], ["skus.tenant_id", "skus.id"]),
        ForeignKeyConstraint(
            ["tenant_id", "stock_id"], ["inventory.tenant_id", "inventory.id"]
        ),
        Index("ix_pick_outcomes_activity", "tenant_id", "warehouse_id", "created_at"),
        ForeignKeyConstraint(
            ["tenant_id", "reviewed_by"], ["workers.tenant_id", "workers.id"]
        ),
        CheckConstraint("mode IN ('complete','short','substitute')", name="mode"),
        CheckConstraint("quantity >= 0", name="nonnegative_quantity"),
    )

    warehouse_id: Mapped[UUID]
    task_id: Mapped[UUID]
    worker_id: Mapped[UUID]
    sku_id: Mapped[UUID]
    stock_id: Mapped[UUID | None]
    quantity: Mapped[int]
    mode: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(240))
    reviewed_by: Mapped[UUID | None]
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SyncReceipt(TenantOwned, Base):
    __tablename__ = "picker_sync_receipts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "worker_id", "event_id"),
        ForeignKeyConstraint(
            ["tenant_id", "worker_id"], ["workers.tenant_id", "workers.id"]
        ),
    )

    worker_id: Mapped[UUID]
    event_id: Mapped[UUID]
    checksum: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict[str, object] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
