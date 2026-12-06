import asyncio
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import URL, func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_layout import login

from app.models import SKU, IngestionReceipt, Inventory, Order, PickGroup, Task


async def warehouse(client: AsyncClient, headers: dict[str, str]) -> str:
    rows = (await client.get("/api/v1/warehouses", headers=headers)).json()
    return "/api/v1/warehouses/" + str(rows[0]["id"])


def order(ref: str, sku: str, quantity: int) -> dict[str, object]:
    return {"external_ref": ref, "lines": [{"sku": sku, "quantity": quantity}]}


@pytest.mark.asyncio
async def test_100_concurrent_claims_assign_every_task_exactly_once(
    client: AsyncClient, postgres: URL
) -> None:
    admin = await login(client, "ecom", "admin")
    picker = await login(client, "ecom", "picker")
    home = await warehouse(client, admin)
    engine = create_async_engine(postgres)
    sessions = async_sessionmaker(engine)
    try:
        async with sessions.begin() as session:
            sku = (
                await session.scalars(select(SKU.id).where(SKU.code == "USB-C"))
            ).one()
            await session.execute(
                update(Inventory).where(Inventory.sku_id == sku).values(on_hand=200)
            )
        submitted = await client.post(
            home + "/orders/webhook",
            headers=admin | {"Idempotency-Key": "100-claim-fixture"},
            json={"orders": [order(f"QUEUE-{i:03d}", "USB-C", 1) for i in range(101)]},
        )
        assert submitted.status_code == 201, submitted.text
        expected = {UUID(group) for group in submitted.json()["group_ids"]}
        assert len(expected) == 101
        async with sessions.begin() as lock:
            # Hold the first group lock while claims run. Claims must skip it
            # and finish before this transaction releases the row.
            held = (
                await lock.scalars(
                    select(PickGroup.id)
                    .where(PickGroup.id.in_(expected))
                    .order_by(PickGroup.created_at, PickGroup.id)
                    .limit(1)
                    .with_for_update()
                )
            ).one()
            claims = await asyncio.wait_for(
                asyncio.gather(
                    *[
                        client.post(home + "/tasks/claim", headers=picker)
                        for _ in range(100)
                    ]
                ),
                timeout=20,
            )
            assert all(response.status_code == 200 for response in claims), [
                r.text for r in claims if r.status_code != 200
            ]
            payloads = [response.json() for response in claims]
            groups = {UUID(result["group_id"]) for result in payloads}
            tasks = [task["id"] for result in payloads for task in result["tasks"]]
            assert groups == expected - {held}
            assert len(tasks) == len(set(tasks)) == 100
            assert all(
                task["sku"] == "USB-C" and task["location_code"] == "C-A-01"
                for result in payloads
                for task in result["tasks"]
            )
            assigned = await lock.scalar(
                select(func.count())
                .select_from(Task)
                .where(
                    Task.pick_group_id.in_(groups),
                    Task.status == "assigned",
                    Task.worker_id.is_not(None),
                )
            )
            assert assigned == 100
            assert (
                await client.post(home + "/tasks/claim", headers=picker)
            ).status_code == 204
        final_claim = await client.post(home + "/tasks/claim", headers=picker)
        assert (
            final_claim.status_code == 200
            and UUID(final_claim.json()["group_id"]) == held
        )
        assert (
            await client.post(home + "/tasks/claim", headers=picker)
        ).status_code == 204
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_racing_allocations_and_idempotency(
    client: AsyncClient, postgres: URL
) -> None:
    admin = await login(client, "ecom", "admin")
    home = await warehouse(client, admin)

    async def submit(key: str, ref: str, quantity: int) -> int:
        response = await client.post(
            home + "/orders/webhook",
            headers=admin | {"Idempotency-Key": key},
            json={"orders": [order(ref, "USB-C", quantity)]},
        )
        return response.status_code

    assert sorted(
        await asyncio.gather(
            submit("large-a", "RACE-A", 70), submit("large-b", "RACE-B", 70)
        )
    ) == [201, 409]
    headers = admin | {"Idempotency-Key": "replay"}
    data = {"orders": [order("REPLAY-ORDER", "USB-C", 27)]}
    first, second = await asyncio.gather(
        *[
            client.post(home + "/orders/webhook", headers=headers, json=data)
            for _ in range(2)
        ]
    )
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert await submit("replay", "REPLAY-ORDER", 1) == 409
    assert await submit("exhausted", "NO-ORDER", 1) == 409
    engine = create_async_engine(postgres)
    try:
        async with async_sessionmaker(engine)() as session:
            reservations = await session.execute(
                select(Inventory.on_hand, Inventory.reserved)
                .join(SKU, SKU.id == Inventory.sku_id)
                .where(SKU.code == "USB-C")
            )
            assert reservations.one() == (100, 100)
            race_orders = await session.scalar(
                select(func.count())
                .select_from(Order)
                .where(
                    Order.external_ref.in_(
                        ["RACE-A", "RACE-B", "REPLAY-ORDER", "NO-ORDER"]
                    )
                )
            )
            assert race_orders == 2
            receipts = await session.scalar(
                select(func.count()).select_from(IngestionReceipt)
            )
            assert receipts == 2
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_csv_batch_assigns_whole_group_and_respects_config(
    client: AsyncClient,
) -> None:
    admin = await login(client, "retail", "admin")
    picker = await login(client, "retail", "picker")
    outsider = await login(client, "ecom", "admin")
    home = await warehouse(client, admin)
    config = {"strategy": "batch", "max_orders_per_batch": 2, "cart_capacity_units": 5}
    assert (
        await client.put(home + "/picking-configuration", headers=picker, json=config)
    ).status_code == 403
    assert (
        await client.put(home + "/picking-configuration", headers=outsider, json=config)
    ).status_code == 404
    assert (
        await client.put(home + "/picking-configuration", headers=admin, json=config)
    ).status_code == 200
    uploaded = await client.post(
        home + "/orders/csv",
        headers=admin | {"Idempotency-Key": "batch-csv"},
        files={
            "file": (
                "orders.csv",
                "external_ref,sku,quantity\nCSV-1,MUG-12,2\nCSV-2,MUG-12,2\nCSV-3,MUG-12,3\n",
                "text/csv",
            )
        },
    )
    assert uploaded.status_code == 201, uploaded.text
    replay = await client.post(
        home + "/orders/webhook",
        headers=admin | {"Idempotency-Key": "batch-csv"},
        json={
            "orders": [
                order("CSV-1", "MUG-12", 2),
                order("CSV-2", "MUG-12", 2),
                order("CSV-3", "MUG-12", 3),
            ]
        },
    )
    assert replay.status_code == 201 and replay.json() == uploaded.json()
    assert (await client.post(home + "/tasks/claim", headers=admin)).status_code == 403
    results = await asyncio.gather(
        *[client.post(home + "/tasks/claim", headers=picker) for _ in range(2)]
    )
    assert all(result.status_code == 200 for result in results)
    groups = [result.json() for result in results]
    assert {group["group_id"] for group in groups} == set(uploaded.json()["group_ids"])
    assert all(group["strategy"] == "batch" for group in groups)
    assert sorted(
        sum(task["quantity"] for task in group["tasks"]) for group in groups
    ) == [3, 4]
    assert (await client.post(home + "/tasks/claim", headers=picker)).status_code == 204
