from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKeyConstraint, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantOwned


class PickWave(TenantOwned, Base):
    __tablename__ = "pick_waves"
    __table_args__ = (
        UniqueConstraint("tenant_id", "warehouse_id", "id"),
        ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"], ["warehouses.tenant_id", "warehouses.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "released_by"], ["workers.tenant_id", "workers.id"]
        ),
    )

    warehouse_id: Mapped[UUID]
    released_by: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(80))
    released_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
