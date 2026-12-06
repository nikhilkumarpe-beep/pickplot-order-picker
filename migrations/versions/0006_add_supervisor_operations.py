"""Add supervisor operations."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "pick_waves",
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("released_by", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column(
            "released_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "released_by"],
            ["workers.tenant_id", "workers.id"],
            name=op.f("fk_pick_waves_tenant_id_released_by_workers"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["warehouses.tenant_id", "warehouses.id"],
            name=op.f("fk_pick_waves_tenant_id_warehouse_id_warehouses"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_pick_waves_tenant_id_tenants")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pick_waves")),
        sa.UniqueConstraint(
            "tenant_id",
            "warehouse_id",
            "id",
            name=op.f("uq_pick_waves_tenant_id_warehouse_id_id"),
        ),
    )
    op.create_index(
        op.f("ix_pick_waves_tenant_id"), "pick_waves", ["tenant_id"], unique=False
    )
    op.add_column(
        "orders",
        sa.Column("priority", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_orders_priority"), "orders", "priority BETWEEN 0 AND 100"
    )
    op.add_column(
        "orders", sa.Column("due_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "pick_groups",
        sa.Column(
            "on_hold", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.add_column("pick_groups", sa.Column("wave_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_pick_groups_tenant_id_warehouse_id_wave_id_pick_waves"),
        "pick_groups",
        "pick_waves",
        ["tenant_id", "warehouse_id", "wave_id"],
        ["tenant_id", "warehouse_id", "id"],
    )
    op.add_column("pick_outcomes", sa.Column("reviewed_by", sa.Uuid(), nullable=True))
    op.add_column(
        "pick_outcomes",
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_pick_outcomes_activity",
        "pick_outcomes",
        ["tenant_id", "warehouse_id", "created_at"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_pick_outcomes_tenant_id_reviewed_by_workers"),
        "pick_outcomes",
        "workers",
        ["tenant_id", "reviewed_by"],
        ["tenant_id", "id"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        op.f("fk_pick_outcomes_tenant_id_reviewed_by_workers"),
        "pick_outcomes",
        type_="foreignkey",
    )
    op.drop_index("ix_pick_outcomes_activity", table_name="pick_outcomes")
    op.drop_column("pick_outcomes", "reviewed_at")
    op.drop_column("pick_outcomes", "reviewed_by")
    op.drop_constraint(
        op.f("fk_pick_groups_tenant_id_warehouse_id_wave_id_pick_waves"),
        "pick_groups",
        type_="foreignkey",
    )
    op.drop_column("pick_groups", "wave_id")
    op.drop_column("pick_groups", "on_hold")
    op.drop_column("orders", "due_at")
    op.drop_constraint(op.f("ck_orders_priority"), "orders", type_="check")
    op.drop_column("orders", "priority")
    op.drop_index(op.f("ix_pick_waves_tenant_id"), table_name="pick_waves")
    op.drop_table("pick_waves")
