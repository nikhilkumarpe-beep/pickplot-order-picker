from enum import StrEnum

from sqlalchemy import Boolean, Enum, String, Text, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Identified, TenantOwned


class Role(StrEnum):
    ADMIN = "admin"
    SUPERVISOR = "supervisor"
    PICKER = "picker"


class Tenant(Identified, Base):
    __tablename__ = "tenants"
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))


class Worker(TenantOwned, Base):
    __tablename__ = "workers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "email"),
    )

    email: Mapped[str] = mapped_column(String(254))
    display_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[Role] = mapped_column(
        Enum(
            Role,
            name="worker_role",
            values_callable=lambda values: [role.value for role in values],
        )
    )
    active: Mapped[bool] = mapped_column(Boolean, server_default=true())
