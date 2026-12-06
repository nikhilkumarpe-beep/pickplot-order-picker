"""Persist simulation runs and order receipt time."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "simulation_runs",
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("layout_revision", sa.Integer(), nullable=False),
        sa.Column("request", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("inputs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "results",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "status", sa.String(length=16), server_default="queued", nullable=False
        ),
        sa.Column("error", sa.String(length=240), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued','running','completed','failed')",
            name=op.f("ck_simulation_runs_status"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "requested_by"],
            ["workers.tenant_id", "workers.id"],
            name=op.f("fk_simulation_runs_tenant_id_requested_by_workers"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["warehouses.tenant_id", "warehouses.id"],
            name=op.f("fk_simulation_runs_tenant_id_warehouse_id_warehouses"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_simulation_runs_tenant_id_tenants"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_simulation_runs")),
    )
    op.create_index(
        "ix_simulation_runs_dispatch",
        "simulation_runs",
        ["status", "lease_until", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_simulation_runs_tenant_id"),
        "simulation_runs",
        ["tenant_id"],
        unique=False,
    )
    op.add_column(
        "orders",
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.execute("""
        UPDATE orders AS o SET received_at = derived.received_at
        FROM (
          SELECT l.tenant_id, l.warehouse_id, l.order_id, min(g.created_at) AS received_at
          FROM order_lines AS l
          JOIN tasks AS t ON (t.tenant_id,t.warehouse_id,t.order_line_id) = (l.tenant_id,l.warehouse_id,l.id)
          JOIN pick_groups AS g ON (g.tenant_id,g.warehouse_id,g.id) = (t.tenant_id,t.warehouse_id,t.pick_group_id)
          GROUP BY l.tenant_id, l.warehouse_id, l.order_id
        ) AS derived
        WHERE (o.tenant_id,o.warehouse_id,o.id) = (derived.tenant_id,derived.warehouse_id,derived.order_id)
    """)
    op.create_index(
        "ix_orders_replay_day",
        "orders",
        ["tenant_id", "warehouse_id", "received_at"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_orders_replay_day", table_name="orders")
    op.drop_column("orders", "received_at")
    op.drop_index(op.f("ix_simulation_runs_tenant_id"), table_name="simulation_runs")
    op.drop_index("ix_simulation_runs_dispatch", table_name="simulation_runs")
    op.drop_table("simulation_runs")
