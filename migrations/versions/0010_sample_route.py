"""Publish a route in existing, untouched sample warehouses."""

import json

import sqlalchemy as sa
from alembic import op

from app.demo.parcel_cage import parcel_cage_v1

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

DEMO = """
    w.code = 'CAGE' AND EXISTS (
        SELECT 1 FROM audit_logs AS a
        WHERE a.tenant_id = w.tenant_id AND a.entity_id = w.id
          AND a.entity_type = 'warehouse' AND a.action = 'warehouse.seeded'
          AND a.details ->> 'scenario' = 'ecom'
    )
"""


def migration(warehouse_change: str, old_zone: str, new_zone: str) -> None:
    op.execute(
        sa.text(
            f"""WITH changed AS (
                UPDATE warehouses AS w {warehouse_change}
                RETURNING w.id, w.tenant_id
            )
            UPDATE zones AS z SET name = :new_zone FROM changed
            WHERE z.warehouse_id = changed.id AND z.tenant_id = changed.tenant_id
              AND z.code = 'PACK' AND z.name = :old_zone"""
        ).bindparams(
            layout=json.dumps(parcel_cage_v1().model_dump(mode="json")),
            old_zone=old_zone,
            new_zone=new_zone,
        )
    )


def upgrade() -> None:
    migration(
        f"""SET layout_graph = CAST(:layout AS jsonb), layout_revision = 1
            WHERE {DEMO} AND w.layout_revision = 0 AND w.layout_graph IS NULL""",
        "Pack",
        "Packing area",
    )


def downgrade() -> None:
    migration(
        f"""SET layout_graph = NULL, layout_revision = 0
            WHERE {DEMO} AND w.layout_revision = 1
              AND w.layout_graph = CAST(:layout AS jsonb)""",
        "Packing area",
        "Pack",
    )
