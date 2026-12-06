"""Add task sequence and tote data and new picking strategies."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("sequence", sa.Integer(), nullable=True))
    op.add_column("tasks", sa.Column("tote", sa.String(100), nullable=True))
    op.drop_constraint(op.f("ck_pick_groups_strategy"), "pick_groups", type_="check")
    op.create_check_constraint(
        op.f("ck_pick_groups_strategy"),
        "pick_groups",
        "strategy IN ('discrete','batch','zone','wave','cluster')",
    )


def downgrade() -> None:
    op.execute("UPDATE pick_groups SET strategy = 'discrete' WHERE strategy = 'zone'")
    op.execute(
        "UPDATE pick_groups SET strategy = 'batch' WHERE strategy IN ('wave','cluster')"
    )
    op.drop_constraint(op.f("ck_pick_groups_strategy"), "pick_groups", type_="check")
    op.create_check_constraint(
        op.f("ck_pick_groups_strategy"),
        "pick_groups",
        "strategy IN ('discrete','batch')",
    )
    op.drop_column("tasks", "tote")
    op.drop_column("tasks", "sequence")
