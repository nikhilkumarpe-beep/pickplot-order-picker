from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_execution import picker_session
from test_layout import login
from test_picker_sync import saved_event
from test_picking import order, warehouse

from app.services.slotting import classify, recommend


def test_abc_classifies_by_share_before_item() -> None:
    assert [item["class"] for item in classify([("C", 3), ("A", 82), ("B", 15)])] == [
        "A",
        "B",
        "C",
    ]


@pytest.mark.asyncio
async def test_fefo_count_and_replenishment_keep_lot_trace(
    client: AsyncClient, postgres: URL
) -> None:
    admin = await login(client, "ecom", "admin")
    picker = await login(client, "ecom", "picker")
    base = await warehouse(client, admin)
    inventory = base + "/inventory"
    expires = datetime.now(UTC).date() + timedelta(days=3)
    for lot, expiry in [
        ("EXPIRED", expires - timedelta(days=5)),
        ("LATER", expires + timedelta(days=1)),
        ("FIRST", expires),
    ]:
        response = await client.post(
            inventory + "/adjustments",
            headers=admin,
            json={
                "sku": "USB-C",
                "location": "C-A-01",
                "lot": lot,
                "expires_on": str(expiry),
                "delta": 10,
                "reason": "Receiving count",
            },
        )
        assert response.status_code == 201, response.text
    invalid = await client.post(
        inventory + "/adjustments",
        headers=admin,
        json={
            "sku": "USB-C",
            "location": "C-A-01",
            "delta": -99,
            "reason": "Adjustment",
        },
    )
    assert invalid.status_code == 409

    setup = await client.put(
        base + "/picking-configuration",
        headers=admin,
        json={"strategy": "discrete", "rotation": "fefo", "require_cycle_count": True},
    )
    assert setup.status_code == 200, setup.text
    submitted = await client.post(
        base + "/orders/webhook",
        headers=admin | {"Idempotency-Key": "fefo"},
        json={"orders": [order("LOT-ORDER", "USB-C", 1)]},
    )
    assert submitted.status_code == 201, submitted.text
    claim = await client.post(base + "/tasks/claim", headers=picker)
    assert claim.status_code == 200, claim.text
    event, headers = saved_event(await picker_session(client))
    event.update(task_id=claim.json()["tasks"][0]["id"], event_id=str(uuid4()))
    scan = {
        "location": "C-A-01",
        "item": "USB-C",
        "quantity": 1,
        "mode": "complete",
        "lot": "LATER",
        "counted": 10,
    }
    wrong = await client.post(
        "/picker/sync", headers=headers, json=event | {"scan": scan}
    )
    assert wrong.json()["status"] == "conflict", wrong.text
    scan["lot"] = "FIRST"
    applied = await client.post(
        "/picker/sync",
        headers=headers,
        json=event | {"event_id": str(uuid4()), "scan": scan},
    )
    assert applied.json()["status"] == "applied", applied.text
    counts = await client.get(inventory + "/cycle-counts", headers=admin)
    assert counts.json()[0]["counted"] == counts.json()[0]["expected"] == 10

    policies = {
        "policies": [
            {
                "sku": "USB-C",
                "source": "C-A-01",
                "target": "C-A-02",
                "minimum": 2,
                "maximum": 5,
            }
        ]
    }
    result = await client.put(inventory + "/min-max", headers=admin, json=policies)
    assert result.status_code == 200, result.text
    assert (
        await client.post(inventory + "/replenishment/plan", headers=admin)
    ).json() == {"created": 1}
    assert (
        await client.post(inventory + "/replenishment/plan", headers=admin)
    ).json() == {"created": 0}
    pending = (await client.get(inventory + "/replenishment", headers=admin)).json()
    completed = await client.post(
        inventory + "/replenishment/" + pending[0]["id"] + "/complete", headers=admin
    )
    assert completed.status_code == 204, completed.text
    snapshot = (await client.get(inventory, headers=admin)).json()
    assert any(
        row["location"] == "C-A-02" and row["lot"] == "FIRST" and row["on_hand"] == 5
        for row in snapshot
    )
    audit = (await client.get(inventory + "/adjustments", headers=admin)).json()
    assert (
        len(audit) == 3 and audit[0]["details"]["before"] == 0 and audit[0]["worker_id"]
    )

    sites = (await client.get("/api/v1/warehouses", headers=admin)).json()
    from sqlalchemy import select

    from app.models import Warehouse

    engine = create_async_engine(postgres)
    try:
        async with async_sessionmaker(engine).begin() as session:
            site = (
                await session.scalars(
                    select(Warehouse).where(Warehouse.id == UUID(sites[0]["id"]))
                )
            ).one()
            await recommend(session, site.tenant_id, site.id)
    finally:
        await engine.dispose()
    recorded = (await client.get(inventory + "/slotting", headers=admin)).json()
    assert recorded["recommendations"][0]["sku"] == "USB-C"
