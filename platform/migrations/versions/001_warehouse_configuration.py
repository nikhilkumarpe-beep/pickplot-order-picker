"""Adopt the Level 1 PostgreSQL schema or create it on a fresh database."""

from alembic import op

revision = "001_warehouse_configuration"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS tenants (
            id uuid PRIMARY KEY, name text NOT NULL, key_digest bytea UNIQUE NOT NULL
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS warehouses (
            tenant_id uuid NOT NULL REFERENCES tenants(id),
            id uuid NOT NULL,
            revision integer NOT NULL CHECK (revision > 0),
            config jsonb NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
    """)


def downgrade() -> None:
    raise RuntimeError(
        "The initial revision can include existing warehouses. Restore a database backup to roll back."
    )
