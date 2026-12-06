import asyncio
import json
import os
import re
from datetime import UTC, datetime, timedelta

import pytest
from conftest import TEST_PASSWORD
from httpx import AsyncClient
from test_execution import picker_session
from test_layout import login
from test_picker_sync import event_stream, saved_event
from test_picking import order, warehouse

ORIGIN = {"Origin": "http://testserver"}


async def supervisor_session(client: AsyncClient, tenant: str) -> tuple[str, str, str]:
    response = await client.post(
        "/supervisor/login",
        headers=ORIGIN,
        data={
            "tenant": tenant,
            "email": "supervisor@example.com",
            "password": TEST_PASSWORD,
        },
        follow_redirects=True,
    )
    assert response.status_code == 200, response.text
    cookie = client.cookies.get("pickplot_supervisor")
    assert cookie
    token = re.search(r'name="csrf" value="([a-f0-9]{64})"', response.text)
    assert token, response.text
    return response.url.path, token.group(1), cookie


@pytest.mark.asyncio
async def test_dashboard_wave_release_priority_and_exception(
    client: AsyncClient,
) -> None:
    admin = await login(client, "ecom", "admin")
    picker = await login(client, "ecom", "picker")
    base = await warehouse(client, admin)
    path, csrf, _ = await supervisor_session(client, "ecom")
    assert (await client.get(path, headers={"HX-Request": "true"})).text.startswith(
        '<div id="dashboard"'
    )
    assert (
        await client.put(
            base + "/picking-configuration",
            headers=admin,
            json={"strategy": "discrete", "manual_release": True},
        )
    ).status_code == 200
    due = (datetime.now(UTC) + timedelta(minutes=15)).isoformat()
    incoming = await client.post(
        base + "/orders/webhook",
        headers=admin | {"Idempotency-Key": "supervisor"},
        json={
            "orders": [
                order("WAVE-A", "USB-C", 1) | {"due_at": due},
                order("WAVE-B", "USB-C", 1),
            ]
        },
    )
    assert incoming.status_code == 201, incoming.text
    groups = incoming.json()["group_ids"]
    low, high = incoming.json()["order_ids"]
    home = await client.get(path)
    assert "At risk" in home.text and "WAVE-A" in home.text
    assert (await client.post(base + "/tasks/claim", headers=picker)).status_code == 204
    priority = await client.post(
        path + f"/orders/{high}/priority",
        headers=ORIGIN,
        data={"csrf": csrf, "value": "90", "reason": "Carrier cutoff"},
    )
    assert priority.status_code == 303, priority.text
    headers = ORIGIN | {
        "HX-Request": "true",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    fields = f"csrf={csrf}&name=AM+wave&groups={groups[0]}&groups={groups[1]}"
    release = await client.post(path + "/waves", headers=headers, content=fields)
    assert release.status_code == 204, release.text
    assert (
        await client.post(path + "/waves", headers=headers, content=fields)
    ).status_code == 409
    claimed = await client.post(base + "/tasks/claim", headers=picker)
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["tasks"][0]["order_ref"] == "WAVE-B"

    event, event_headers = saved_event(await picker_session(client))
    scan = {
        "location": "C-A-01",
        "item": "USB-C",
        "quantity": 0,
        "mode": "short",
        "reason": "Bin empty",
    }
    result = await client.post(
        "/picker/sync", headers=event_headers, json=event | {"scan": scan}
    )
    assert result.json()["status"] == "applied", result.text
    dashboard = (await client.get(path)).text
    assert "Bin empty" in dashboard and "0.0%" in dashboard
    assert "C-A-01" in dashboard and "1 <small>lines/hr</small>" in dashboard
    acknowledgement = re.search(r'action="([^"]+/exceptions/[^"]+)"', dashboard)
    assert acknowledgement
    assert (
        await client.post(acknowledgement.group(1), headers=ORIGIN, data={"csrf": csrf})
    ).status_code == 303
    assert "Bin empty" not in (await client.get(path)).text
    other, other_csrf, _ = await supervisor_session(client, "retail")
    assert (await client.get(path)).status_code == 404
    assert "WAVE-A" not in (await client.get(other)).text
    assert (
        await client.post(
            other + f"/orders/{low}/priority",
            headers=ORIGIN,
            data={"csrf": other_csrf, "value": 9, "reason": "Test"},
        )
    ).status_code == 404


@pytest.mark.asyncio
async def test_supervisor_push_is_warehouse_scoped(client: AsyncClient) -> None:
    if os.getenv("PICKPLOT_RUN_REDIS_TESTS") != "1":
        pytest.skip("Requires Redis pub/sub.")
    admin = await login(client, "ecom", "admin")
    base = await warehouse(client, admin)
    first, _, token = await supervisor_session(client, "ecom")
    second, _, other_token = await supervisor_session(client, "retail")
    async with (
        event_stream(token, first + "/events", "pickplot_supervisor") as active,
        event_stream(
            other_token, second + "/events", "pickplot_supervisor"
        ) as outsider,
    ):
        submitted = await client.post(
            base + "/orders/webhook",
            headers=admin | {"Idempotency-Key": "push"},
            json={"orders": [order("PUSH", "USB-C", 1)]},
        )
        assert submitted.status_code == 201, submitted.text
        assert json.loads(
            (await asyncio.wait_for(active.get(), timeout=4))["text"]
        ) == {"type": "picking.changed"}
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(outsider.get(), timeout=1.2)
