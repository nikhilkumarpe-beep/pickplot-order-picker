"""Persist idempotent picker sync receipts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "picker_sync_receipts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("worker_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("checksum", sa.String(64), nullable=False),
        sa.Column("result", postgresql.JSONB(none_as_null=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_picker_sync_receipts"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name="fk_picker_sync_receipts_tenant_id_tenants",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "worker_id"],
            ["workers.tenant_id", "workers.id"],
            name="fk_picker_sync_receipts_tenant_id_worker_id_workers",
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "worker_id",
            "event_id",
            name="uq_picker_sync_receipts_tenant_id_worker_id_event_id",
        ),
    )
    op.create_index(
        "ix_picker_sync_receipts_tenant_id", "picker_sync_receipts", ["tenant_id"]
    )


def downgrade() -> None:
    op.drop_table("picker_sync_receipts")
