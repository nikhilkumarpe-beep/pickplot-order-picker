from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from test_layout import login
from test_picking import order, warehouse

from app.schemas.picking import IncomingLine, IncomingOrder, PickingConfiguration
from app.schemas.rules import Actions, Conditions, ItemProfile, PickRule, RuleBook
from app.services.errors import InvalidConfiguration
from app.services.rules import check_tote, order_policy, resolve


def test_typed_rules_apply_first_action_and_check_tote() -> None:
    book = RuleBook(
        items={"A": ItemProfile(hazmat=True, weight_g=30, cube_cm3=40)},
        rules=[
            PickRule(
                name="Hazmat",
                when=Conditions(hazmat=True),
                then=Actions(zone="H", priority=95),
            ),
            PickRule(
                name="Bulk",
                when=Conditions(minimum_units=2),
                then=Actions(priority=5, deadline="same_day"),
            ),
        ],
    )
    line = IncomingLine(sku="A", quantity=2)
    actions = resolve(book, line)
    order = IncomingOrder(external_ref="AA", lines=[line])
    now = datetime(2026, 12, 6, 9, tzinfo=UTC)
    applied = order_policy(order, [actions], now)
    assert (actions.zone, applied.priority, applied.due_at) == (
        "H",
        95,
        now.replace(hour=23, minute=59, second=59),
    )
    check_tote(
        order,
        book,
        PickingConfiguration(strategy="discrete", tote_weight_g=60, tote_cube_cm3=80),
    )
    with pytest.raises(InvalidConfiguration):
        check_tote(
            order, book, PickingConfiguration(strategy="discrete", tote_cube_cm3=79)
        )


@pytest.mark.asyncio
async def test_cluster_totes_and_wave_hold(client: AsyncClient) -> None:
    admin = await login(client, "ecom", "admin")
    picker = await login(client, "ecom", "picker")
    base = await warehouse(client, admin)
    for strategy, expected in [("cluster", 200), ("wave", 204)]:
        configuration = await client.put(
            base + "/picking-configuration",
            headers=admin,
            json={
                "strategy": strategy,
                "max_orders_per_batch": 5,
                "sequence_weight_fragile": True,
            },
        )
        assert configuration.status_code == 200, configuration.text
        submitted = await client.post(
            base + "/orders/webhook",
            headers=admin | {"Idempotency-Key": strategy},
            json={
                "orders": [
                    order(strategy + "-A", "USB-C", 1),
                    order(strategy + "-B", "USB-C", 1),
                ]
            },
        )
        assert submitted.status_code == 201, submitted.text
        claim = await client.post(base + "/tasks/claim", headers=picker)
        assert claim.status_code == expected, claim.text
        if strategy == "cluster":
            assert [
                (task["tote"], task["sequence"]) for task in claim.json()["tasks"]
            ] == [
                ("cluster-A", 0),
                ("cluster-B", 1),
            ]
