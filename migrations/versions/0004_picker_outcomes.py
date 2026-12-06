"""picker_outcomes

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-06 06:58:46.742860

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_unique_constraint(
        op.f("uq_tasks_tenant_id_warehouse_id_id"),
        "tasks",
        ["tenant_id", "warehouse_id", "id"],
    )
    op.create_table(
        "pick_outcomes",
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("worker_id", sa.Uuid(), nullable=False),
        sa.Column("sku_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=240), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "mode IN ('complete','short','substitute')",
            name=op.f("ck_pick_outcomes_mode"),
        ),
        sa.CheckConstraint(
            "quantity >= 0", name=op.f("ck_pick_outcomes_nonnegative_quantity")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "sku_id"],
            ["skus.tenant_id", "skus.id"],
            name=op.f("fk_pick_outcomes_tenant_id_sku_id_skus"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id", "task_id"],
            ["tasks.tenant_id", "tasks.warehouse_id", "tasks.id"],
            name=op.f("fk_pick_outcomes_tenant_id_warehouse_id_task_id_tasks"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "worker_id"],
            ["workers.tenant_id", "workers.id"],
            name=op.f("fk_pick_outcomes_tenant_id_worker_id_workers"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_pick_outcomes_tenant_id_tenants"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pick_outcomes")),
        sa.UniqueConstraint(
            "tenant_id",
            "warehouse_id",
            "task_id",
            name=op.f("uq_pick_outcomes_tenant_id_warehouse_id_task_id"),
        ),
    )
    op.create_index(
        op.f("ix_pick_outcomes_tenant_id"), "pick_outcomes", ["tenant_id"], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_pick_outcomes_tenant_id"), table_name="pick_outcomes")
    op.drop_table("pick_outcomes")
    op.drop_constraint(
        op.f("uq_tasks_tenant_id_warehouse_id_id"), "tasks", type_="unique"
    )
