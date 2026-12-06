from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantOwned


class SimulationRun(TenantOwned, Base):
    __tablename__ = "simulation_runs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"], ["warehouses.tenant_id", "warehouses.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "requested_by"], ["workers.tenant_id", "workers.id"]
        ),
        CheckConstraint(
            "status IN ('queued','running','completed','failed')", name="status"
        ),
        Index("ix_simulation_runs_dispatch", "status", "lease_until", "created_at"),
    )
    warehouse_id: Mapped[UUID]
    requested_by: Mapped[UUID]
    layout_revision: Mapped[int]
    request: Mapped[dict[str, object]] = mapped_column(JSONB)
    inputs: Mapped[dict[str, object]] = mapped_column(JSONB)
    results: Mapped[list[dict[str, object]] | None] = mapped_column(
        JSONB(none_as_null=True)
    )
    status: Mapped[str] = mapped_column(String(16), server_default="queued")
    error: Mapped[str | None] = mapped_column(String(240))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
