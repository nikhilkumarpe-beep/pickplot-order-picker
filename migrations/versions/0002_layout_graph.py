"""Persist editable warehouse routing graphs and revision numbers."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "warehouses", sa.Column("layout_graph", postgresql.JSONB(), nullable=True)
    )
    op.add_column(
        "warehouses",
        sa.Column("layout_revision", sa.Integer(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("warehouses", "layout_revision")
    op.drop_column("warehouses", "layout_graph")
