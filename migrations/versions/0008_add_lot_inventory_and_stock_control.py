"""Add lot inventory and stock control."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "slotting_snapshots",
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "recommendations", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["warehouses.tenant_id", "warehouses.id"],
            name=op.f("fk_slotting_snapshots_tenant_id_warehouse_id_warehouses"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_slotting_snapshots_tenant_id_tenants"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_slotting_snapshots")),
        sa.UniqueConstraint(
            "tenant_id",
            "warehouse_id",
            name=op.f("uq_slotting_snapshots_tenant_id_warehouse_id"),
        ),
    )
    op.create_index(
        op.f("ix_slotting_snapshots_tenant_id"),
        "slotting_snapshots",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "replenishments",
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("sku_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "quantity > 0 AND source_id <> target_id",
            name=op.f("ck_replenishments_movement"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "sku_id"],
            ["skus.tenant_id", "skus.id"],
            name=op.f("fk_replenishments_tenant_id_sku_id_skus"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id", "source_id"],
            ["locations.tenant_id", "locations.warehouse_id", "locations.id"],
            name=op.f("fk_replenishments_tenant_id_warehouse_id_source_id_locations"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id", "target_id"],
            ["locations.tenant_id", "locations.warehouse_id", "locations.id"],
            name=op.f("fk_replenishments_tenant_id_warehouse_id_target_id_locations"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id"],
            ["warehouses.tenant_id", "warehouses.id"],
            name=op.f("fk_replenishments_tenant_id_warehouse_id_warehouses"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_replenishments_tenant_id_tenants"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_replenishments")),
    )
    op.create_index(
        "ix_replenishments_pending",
        "replenishments",
        ["tenant_id", "warehouse_id", "target_id", "sku_id"],
        unique=True,
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.create_index(
        op.f("ix_replenishments_tenant_id"),
        "replenishments",
        ["tenant_id"],
        unique=False,
    )
    op.add_column("inventory", sa.Column("lot", sa.String(length=64), nullable=True))
    op.add_column("inventory", sa.Column("expires_on", sa.Date(), nullable=True))
    op.add_column(
        "inventory",
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.drop_constraint(
        op.f("uq_inventory_tenant_id_location_id_sku_id"), "inventory", type_="unique"
    )
    op.create_unique_constraint(
        op.f("uq_inventory_tenant_id_id"), "inventory", ["tenant_id", "id"]
    )
    op.create_unique_constraint(
        op.f("uq_inventory_tenant_id_location_id_sku_id_lot"),
        "inventory",
        ["tenant_id", "location_id", "sku_id", "lot"],
        postgresql_nulls_not_distinct=True,
    )
    op.create_table(
        "stock_counts",
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("stock_id", sa.Uuid(), nullable=False),
        sa.Column("worker_id", sa.Uuid(), nullable=False),
        sa.Column("expected", sa.Integer(), nullable=False),
        sa.Column("counted", sa.Integer(), nullable=False),
        sa.Column(
            "counted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "counted >= 0 AND expected >= 0", name=op.f("ck_stock_counts_quantity")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "stock_id"],
            ["inventory.tenant_id", "inventory.id"],
            name=op.f("fk_stock_counts_tenant_id_stock_id_inventory"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "warehouse_id", "task_id"],
            ["tasks.tenant_id", "tasks.warehouse_id", "tasks.id"],
            name=op.f("fk_stock_counts_tenant_id_warehouse_id_task_id_tasks"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "worker_id"],
            ["workers.tenant_id", "workers.id"],
            name=op.f("fk_stock_counts_tenant_id_worker_id_workers"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_stock_counts_tenant_id_tenants"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_counts")),
        sa.UniqueConstraint(
            "tenant_id",
            "warehouse_id",
            "task_id",
            name=op.f("uq_stock_counts_tenant_id_warehouse_id_task_id"),
        ),
    )
    op.create_index(
        op.f("ix_stock_counts_tenant_id"), "stock_counts", ["tenant_id"], unique=False
    )
    op.add_column("pick_outcomes", sa.Column("stock_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_pick_outcomes_tenant_id_stock_id_inventory"),
        "pick_outcomes",
        "inventory",
        ["tenant_id", "stock_id"],
        ["tenant_id", "id"],
    )
    op.add_column("tasks", sa.Column("stock_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_tasks_tenant_id_stock_id_inventory"),
        "tasks",
        "inventory",
        ["tenant_id", "stock_id"],
        ["tenant_id", "id"],
    )
    op.execute("""
        UPDATE tasks AS t SET stock_id = i.id
        FROM order_lines AS l, inventory AS i
        WHERE (l.tenant_id,l.warehouse_id,l.id) = (t.tenant_id,t.warehouse_id,t.order_line_id)
          AND (i.tenant_id,i.location_id,i.sku_id) = (t.tenant_id,t.location_id,l.sku_id)
    """)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        op.f("fk_tasks_tenant_id_stock_id_inventory"), "tasks", type_="foreignkey"
    )
    op.drop_column("tasks", "stock_id")
    op.drop_constraint(
        op.f("fk_pick_outcomes_tenant_id_stock_id_inventory"),
        "pick_outcomes",
        type_="foreignkey",
    )
    op.drop_column("pick_outcomes", "stock_id")
    op.drop_index(op.f("ix_stock_counts_tenant_id"), table_name="stock_counts")
    op.drop_table("stock_counts")
    op.drop_constraint(
        op.f("uq_inventory_tenant_id_location_id_sku_id_lot"),
        "inventory",
        type_="unique",
    )
    op.drop_constraint(op.f("uq_inventory_tenant_id_id"), "inventory", type_="unique")
    op.create_unique_constraint(
        op.f("uq_inventory_tenant_id_location_id_sku_id"),
        "inventory",
        ["tenant_id", "location_id", "sku_id"],
        postgresql_nulls_not_distinct=False,
    )
    op.drop_column("inventory", "received_at")
    op.drop_column("inventory", "expires_on")
    op.drop_column("inventory", "lot")
    op.drop_index(op.f("ix_replenishments_tenant_id"), table_name="replenishments")
    op.drop_index(
        "ix_replenishments_pending",
        table_name="replenishments",
        postgresql_where=sa.text("closed_at IS NULL"),
    )
    op.drop_table("replenishments")
    op.drop_index(
        op.f("ix_slotting_snapshots_tenant_id"), table_name="slotting_snapshots"
    )
    op.drop_table("slotting_snapshots")
