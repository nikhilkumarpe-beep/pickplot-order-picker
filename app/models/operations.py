from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantOwned


class SKU(TenantOwned, Base):
    __tablename__ = "skus"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "code"),
    )

    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(160))


class Inventory(TenantOwned, Base):
    __tablename__ = "inventory"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint(
            "tenant_id",
            "location_id",
            "sku_id",
            "lot",
            postgresql_nulls_not_distinct=True,
        ),
        ForeignKeyConstraint(
            ["tenant_id", "location_id"], ["locations.tenant_id", "locations.id"]
        ),
        ForeignKeyConstraint(["tenant_id", "sku_id"], ["skus.tenant_id", "skus.id"]),
        CheckConstraint(
            "on_hand >= 0 AND reserved >= 0 AND reserved <= on_hand",
            name="stock_bounds",
        ),
    )

    location_id: Mapped[UUID]
    sku_id: Mapped[UUID]
    on_hand: Mapped[int]
    reserved: Mapped[int]
    lot: Mapped[str | None] = mapped_column(String(64))
    expires_on: Mapped[date | None] = mapped_column(Date)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Order(TenantOwned, Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "warehouse_id", "id"),
        UniqueConstraint("tenant_id", "external_ref"),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"], ["warehouses.tenant_id", "warehouses.id"]
        ),
        CheckConstraint("status IN ('open','completed','cancelled')", name="status"),
        CheckConstraint("priority BETWEEN 0 AND 100", name="priority"),
        Index("ix_orders_replay_day", "tenant_id", "warehouse_id", "received_at"),
    )

    warehouse_id: Mapped[UUID]
    external_ref: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), server_default="open")
    priority: Mapped[int] = mapped_column(server_default="0")
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OrderLine(TenantOwned, Base):
    __tablename__ = "order_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "warehouse_id", "id"),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id", "order_id"],
            ["orders.tenant_id", "orders.warehouse_id", "orders.id"],
        ),
        ForeignKeyConstraint(["tenant_id", "sku_id"], ["skus.tenant_id", "skus.id"]),
        CheckConstraint("quantity > 0", name="positive_quantity"),
    )

    warehouse_id: Mapped[UUID]
    order_id: Mapped[UUID]
    sku_id: Mapped[UUID]
    quantity: Mapped[int]


class PickGroup(TenantOwned, Base):
    __tablename__ = "pick_groups"
    __table_args__ = (
        UniqueConstraint("tenant_id", "warehouse_id", "id"),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"], ["warehouses.tenant_id", "warehouses.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id", "wave_id"],
            ["pick_waves.tenant_id", "pick_waves.warehouse_id", "pick_waves.id"],
        ),
        CheckConstraint(
            "strategy IN ('discrete','batch','zone','wave','cluster')", name="strategy"
        ),
        CheckConstraint("task_count > 0", name="positive_task_count"),
        Index(
            "ix_pick_groups_unclaimed",
            "tenant_id",
            "warehouse_id",
            "created_at",
            "id",
            postgresql_where=text("claimed_at IS NULL"),
        ),
    )
    warehouse_id: Mapped[UUID]
    strategy: Mapped[str] = mapped_column(String(15))
    task_count: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    on_hold: Mapped[bool] = mapped_column(server_default=false())
    wave_id: Mapped[UUID | None]
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class IngestionReceipt(TenantOwned, Base):
    __tablename__ = "ingestion_receipts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "warehouse_id", "key"),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"], ["warehouses.tenant_id", "warehouses.id"]
        ),
    )
    warehouse_id: Mapped[UUID]
    key: Mapped[str] = mapped_column(String(128))
    request_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict[str, object] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )


class Task(TenantOwned, Base):
    __tablename__ = "tasks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "warehouse_id", "id"),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id", "pick_group_id"],
            ["pick_groups.tenant_id", "pick_groups.warehouse_id", "pick_groups.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "stock_id"], ["inventory.tenant_id", "inventory.id"]
        ),
        Index("ix_tasks_group", "tenant_id", "warehouse_id", "pick_group_id"),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id", "order_line_id"],
            ["order_lines.tenant_id", "order_lines.warehouse_id", "order_lines.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id", "location_id"],
            ["locations.tenant_id", "locations.warehouse_id", "locations.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "worker_id"], ["workers.tenant_id", "workers.id"]
        ),
        CheckConstraint("quantity > 0", name="positive_quantity"),
        CheckConstraint(
            "status IN ('queued','assigned','completed','cancelled')", name="status"
        ),
    )

    warehouse_id: Mapped[UUID]
    pick_group_id: Mapped[UUID | None]
    order_line_id: Mapped[UUID]
    location_id: Mapped[UUID]
    worker_id: Mapped[UUID | None]
    quantity: Mapped[int]
    stock_id: Mapped[UUID | None]
    sequence: Mapped[int | None]
    tote: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), server_default="queued")


class AuditLog(TenantOwned, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "worker_id"], ["workers.tenant_id", "workers.id"]
        ),
    )

    worker_id: Mapped[UUID | None]
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str] = mapped_column(String(80))
    entity_id: Mapped[UUID]
    details: Mapped[dict[str, object]] = mapped_column(JSONB)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
