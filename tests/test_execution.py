import asyncio
import re
from pathlib import Path

import pytest
from conftest import TEST_PASSWORD
from httpx import AsyncClient
from sqlalchemy import URL, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_layout import login

from app.models import SKU, Inventory, PickOutcome
from app.schemas.graph import GraphLayout

ORIGIN = {"Origin": "http://testserver", "HX-Request": "true"}
PICK = re.compile(r'action="(/picker/[^"]+/tasks/[^"]+)"')
CSRF = re.compile(r'name="csrf" value="([^"]+)"')


def current_form(html: str) -> tuple[str, str]:
    action = PICK.search(html)
    csrf = CSRF.search(html)
    assert action is not None and csrf is not None
    return action[1], csrf[1]


async def picker_session(client: AsyncClient) -> str:
    response = await client.post(
        "/picker/login",
        headers=ORIGIN,
        data={
            "tenant": "ecom",
            "email": "picker@example.com",
            "password": TEST_PASSWORD,
        },
    )
    assert response.status_code == 303, response.text
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "samesite=strict" in response.headers["set-cookie"].lower()
    page = await client.get("/picker")
    assert (
        page.status_code == 200 and page.headers["cache-control"] == "no-store, private"
    )
    return page.text


async def counts(
    postgres: URL,
) -> tuple[dict[str, tuple[int, int]], list[tuple[str, int]]]:
    engine = create_async_engine(postgres)
    try:
        async with async_sessionmaker(engine)() as session:
            inventory = await session.execute(
                select(SKU.code, Inventory.on_hand, Inventory.reserved)
                .join(Inventory, Inventory.sku_id == SKU.id)
                .where(SKU.code.in_(["USB-C", "USB-C-ALT"]))
            )
            outcomes = await session.execute(
                select(PickOutcome.mode, PickOutcome.quantity)
            )
            return {
                code: (on_hand, reserved) for code, on_hand, reserved in inventory
            }, sorted((mode, quantity) for mode, quantity in outcomes)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_picker_map_wrong_scans_and_concurrent_confirmation(
    client: AsyncClient, postgres: URL
) -> None:
    admin = await login(client, "ecom", "admin")
    warehouse = (await client.get("/api/v1/warehouses", headers=admin)).json()[0]
    seeded_page = await picker_session(client)
    assert "Packing area" in seeded_page and 'class="route-line"' in seeded_page
    source = Path("app/static/layout-example.json").read_text()
    graph = GraphLayout.model_validate_json(source)
    put = await client.put(
        f"/api/v1/warehouses/{warehouse['id']}/layout",
        headers=admin,
        json={
            "revision": 1,
            "pattern": warehouse["location_pattern"],
            "graph": graph.model_dump(),
        },
    )
    assert put.status_code == 200, put.text
    html = await picker_session(client)
    assert "Ground floor · Packing area" in html and 'class="map-pick"' in html
    assert 'class="route-line"' in html
    action, csrf = current_form(html)
    good = {
        "csrf": csrf,
        "location": "C-A-01",
        "item": "USB-C",
        "quantity": "3",
        "mode": "complete",
    }
    for changes, expected in (
        ({"location": "C-A-02"}, "Wrong location"),
        ({"item": "USB-C-ALT"}, "Wrong item"),
        ({"quantity": "2"}, "exact assigned quantity"),
        ({"quantity": "2.5"}, "whole-unit quantity"),
    ):
        result = await client.post(action, headers=ORIGIN, data=good | changes)
        assert result.status_code == 200 and expected in result.text
    assert (
        await client.post(action, headers=ORIGIN, data=good | {"csrf": "fake"})
    ).status_code == 403
    assert (
        await client.post(
            action, headers=ORIGIN | {"Origin": "http://elsewhere"}, data=good
        )
    ).status_code == 403
    before, outcomes = await counts(postgres)
    assert before["USB-C"] == (100, 3) and not outcomes
    results = await asyncio.gather(
        *(client.post(action, headers=ORIGIN, data=good) for _ in range(2))
    )
    assert sum("Recorded complete" in result.text for result in results) == 1
    assert all("<html" not in result.text for result in results)
    after, outcomes = await counts(postgres)
    assert after["USB-C"] == (97, 0)
    assert outcomes == [("complete", 3)]


@pytest.mark.asyncio
async def test_short_pick_and_policy_gated_substitution(
    client: AsyncClient, postgres: URL
) -> None:
    html = await picker_session(client)
    action, csrf = current_form(html)
    short = {
        "csrf": csrf,
        "location": "C-A-01",
        "item": "USB-C",
        "quantity": "1",
        "mode": "short",
        "reason": "Shelf shortage",
    }
    missing_reason = await client.post(
        action, headers=ORIGIN, data=short | {"reason": ""}
    )
    assert "short-pick reason" in missing_reason.text
    assert (
        "Recorded short" in (await client.post(action, headers=ORIGIN, data=short)).text
    )
    admin = await login(client, "ecom", "admin")
    warehouse = (await client.get("/api/v1/warehouses", headers=admin)).json()[0]
    home = f"/api/v1/warehouses/{warehouse['id']}"
    response = await client.post(
        home + "/orders/webhook",
        headers=admin | {"Idempotency-Key": "sub-pick"},
        json={
            "orders": [
                {"external_ref": "SUB-01", "lines": [{"sku": "USB-C", "quantity": 2}]}
            ]
        },
    )
    assert response.status_code == 201, response.text
    claim = await client.post(
        f"/picker/{warehouse['id']}/claim", headers=ORIGIN, data={"csrf": csrf}
    )
    action, _ = current_form(claim.text)
    policy = home + "/substitutions"
    assert (
        await client.put(policy, headers=admin, json={"substitutions": {}})
    ).status_code == 200
    substitution = {
        "csrf": csrf,
        "location": "C-A-01",
        "item": "USB-C-ALT",
        "quantity": "2",
        "mode": "substitute",
        "reason": "Customer approved",
    }
    assert (
        "not approved"
        in (await client.post(action, headers=ORIGIN, data=substitution)).text
    )
    assert (
        await client.put(
            policy, headers=admin, json={"substitutions": {"USB-C": ["USB-C-ALT"]}}
        )
    ).status_code == 200
    assert (
        "Recorded substitute"
        in (await client.post(action, headers=ORIGIN, data=substitution)).text
    )
    after, outcomes = await counts(postgres)
    assert after == {"USB-C": (99, 0), "USB-C-ALT": (13, 0)}
    assert outcomes == [("short", 1), ("substitute", 2)]
