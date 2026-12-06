from uuid import UUID

from sqlalchemy import ForeignKeyConstraint, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantOwned


class Warehouse(TenantOwned, Base):
    __tablename__ = "warehouses"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "code"),
    )

    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    location_pattern: Mapped[str] = mapped_column(String(120))
    layout: Mapped[dict[str, object]] = mapped_column(JSONB)
    layout_graph: Mapped[dict[str, object] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    layout_revision: Mapped[int] = mapped_column(server_default="0")
    picking_strategy: Mapped[str] = mapped_column(String(80))
    rules: Mapped[dict[str, object]] = mapped_column(JSONB)


class Zone(TenantOwned, Base):
    __tablename__ = "zones"
    __table_args__ = (
        UniqueConstraint("tenant_id", "warehouse_id", "id"),
        UniqueConstraint("tenant_id", "warehouse_id", "code"),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"], ["warehouses.tenant_id", "warehouses.id"]
        ),
    )

    warehouse_id: Mapped[UUID]
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))


class Location(TenantOwned, Base):
    __tablename__ = "locations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "warehouse_id", "id"),
        UniqueConstraint("tenant_id", "warehouse_id", "code"),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id", "zone_id"],
            ["zones.tenant_id", "zones.warehouse_id", "zones.id"],
        ),
    )

    warehouse_id: Mapped[UUID]
    zone_id: Mapped[UUID]
    code: Mapped[str] = mapped_column(String(64))
    x: Mapped[int]
    y: Mapped[int]
    level: Mapped[int]
