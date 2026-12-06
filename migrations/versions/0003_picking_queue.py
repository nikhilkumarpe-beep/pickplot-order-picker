"""picking_queue

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-06 06:38:02.299479

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "ingestion_receipts",
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "result",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["warehouses.tenant_id", "warehouses.id"],
            name=op.f("fk_ingestion_receipts_tenant_id_warehouse_id_warehouses"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_ingestion_receipts_tenant_id_tenants"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ingestion_receipts")),
        sa.UniqueConstraint(
            "tenant_id",
            "warehouse_id",
            "key",
            name=op.f("uq_ingestion_receipts_tenant_id_warehouse_id_key"),
        ),
    )
    op.create_index(
        op.f("ix_ingestion_receipts_tenant_id"),
        "ingestion_receipts",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "pick_groups",
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("strategy", sa.String(length=15), nullable=False),
        sa.Column("task_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "strategy IN ('discrete','batch')", name=op.f("ck_pick_groups_strategy")
        ),
        sa.CheckConstraint(
            "task_count > 0", name=op.f("ck_pick_groups_positive_task_count")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["warehouses.tenant_id", "warehouses.id"],
            name=op.f("fk_pick_groups_tenant_id_warehouse_id_warehouses"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_pick_groups_tenant_id_tenants")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pick_groups")),
        sa.UniqueConstraint(
            "tenant_id",
            "warehouse_id",
            "id",
            name=op.f("uq_pick_groups_tenant_id_warehouse_id_id"),
        ),
    )
    op.create_index(
        op.f("ix_pick_groups_tenant_id"), "pick_groups", ["tenant_id"], unique=False
    )
    op.create_index(
        "ix_pick_groups_unclaimed",
        "pick_groups",
        ["tenant_id", "warehouse_id", "created_at", "id"],
        unique=False,
        postgresql_where=sa.text("claimed_at IS NULL"),
    )
    op.add_column("tasks", sa.Column("pick_group_id", sa.Uuid(), nullable=True))
    op.create_index(
        "ix_tasks_group",
        "tasks",
        ["tenant_id", "warehouse_id", "pick_group_id"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_tasks_tenant_id_warehouse_id_pick_group_id_pick_groups"),
        "tasks",
        "pick_groups",
        ["tenant_id", "warehouse_id", "pick_group_id"],
        ["tenant_id", "warehouse_id", "id"],
    )

    op.execute("""
        INSERT INTO pick_groups (id, tenant_id, warehouse_id, strategy, task_count)
        SELECT id, tenant_id, warehouse_id, 'discrete', 1
        FROM tasks WHERE status = 'queued' AND worker_id IS NULL
    """)
    op.execute("""
        UPDATE tasks SET pick_group_id = id
        WHERE status = 'queued' AND worker_id IS NULL
    """)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        op.f("fk_tasks_tenant_id_warehouse_id_pick_group_id_pick_groups"),
        "tasks",
        type_="foreignkey",
    )
    op.drop_index("ix_tasks_group", table_name="tasks")
    op.drop_column("tasks", "pick_group_id")
    op.drop_index(
        "ix_pick_groups_unclaimed",
        table_name="pick_groups",
        postgresql_where=sa.text("claimed_at IS NULL"),
    )
    op.drop_index(op.f("ix_pick_groups_tenant_id"), table_name="pick_groups")
    op.drop_table("pick_groups")
    op.drop_index(
        op.f("ix_ingestion_receipts_tenant_id"), table_name="ingestion_receipts"
    )
    op.drop_table("ingestion_receipts")
