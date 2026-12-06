from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    func,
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
        UniqueConstraint("tenant_id", "location_id", "sku_id"),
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


class Order(TenantOwned, Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("tenant_id", "warehouse_id", "id"),
        UniqueConstraint("tenant_id", "external_ref"),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"], ["warehouses.tenant_id", "warehouses.id"]
        ),
        CheckConstraint("status IN ('open','completed','cancelled')", name="status"),
    )

    warehouse_id: Mapped[UUID]
    external_ref: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), server_default="open")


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


class Task(TenantOwned, Base):
    __tablename__ = "tasks"
    __table_args__ = (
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
    order_line_id: Mapped[UUID]
    location_id: Mapped[UUID]
    worker_id: Mapped[UUID | None]
    quantity: Mapped[int]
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
