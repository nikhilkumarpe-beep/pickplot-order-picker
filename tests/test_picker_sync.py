import asyncio
import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from conftest import TEST_PASSWORD
from httpx import AsyncClient
from sqlalchemy import URL
from starlette.types import Message, Scope
from test_execution import ORIGIN, counts, current_form, picker_session

from app.main import app


def saved_event(html: str) -> tuple[dict[str, object], dict[str, str]]:
    action, csrf = current_form(html)
    _, _, warehouse, _, task = action.split("/")
    return {
        "event_id": str(uuid4()),
        "warehouse_id": warehouse,
        "task_id": task,
        "scan": {
            "location": "C-A-01",
            "item": "USB-C",
            "quantity": 3,
            "mode": "complete",
        },
    }, ORIGIN | {"X-Picker-CSRF": csrf}


@pytest.mark.asyncio
async def test_concurrent_duplicate_scan_is_applied_once(
    client: AsyncClient, postgres: URL
) -> None:
    event, headers = saved_event(await picker_session(client))
    assert (
        await client.post("/picker/sync", headers=ORIGIN, json=event)
    ).status_code == 403
    replies = await asyncio.gather(
        *[client.post("/picker/sync", headers=headers, json=event) for _ in range(10)]
    )
    assert all(
        reply.status_code == 200 and reply.json() == replies[0].json()
        for reply in replies
    )
    assert replies[0].json()["status"] == "applied"
    assert replies[0].headers["cache-control"] == "no-store, private"
    changed = event | {
        "scan": {
            "location": "C-A-01",
            "item": "USB-C",
            "quantity": 2,
            "mode": "short",
            "reason": "short",
        }
    }
    assert (
        await client.post("/picker/sync", headers=headers, json=changed)
    ).status_code == 409
    after, outcomes = await counts(postgres)
    assert after["USB-C"] == (97, 0)
    assert outcomes == [("complete", 3)]


@pytest.mark.asyncio
async def test_server_receipts_keep_conflicts_stable_and_reject_stale_work(
    client: AsyncClient,
    postgres: URL,
) -> None:
    event, headers = saved_event(await picker_session(client))
    bad = event | {
        "scan": {
            "location": "C-A-02",
            "item": "USB-C",
            "quantity": 3,
            "mode": "complete",
        }
    }
    rejected = await client.post("/picker/sync", headers=headers, json=bad)
    assert rejected.status_code == 200 and rejected.json()["status"] == "conflict"
    assert "Wrong location" in rejected.json()["detail"]
    count, outcomes = await counts(postgres)
    assert count["USB-C"] == (100, 3) and not outcomes

    valid = event | {"event_id": str(uuid4())}
    applied = await client.post("/picker/sync", headers=headers, json=valid)
    assert applied.json()["status"] == "applied"
    repeat = await client.post("/picker/sync", headers=headers, json=bad)
    assert repeat.json() == rejected.json()
    stale = await client.post(
        "/picker/sync", headers=headers, json=event | {"event_id": str(uuid4())}
    )
    assert (
        stale.json()["status"] == "conflict"
        and "no longer assigned" in stale.json()["detail"]
    )
    assert (await counts(postgres))[1] == [("complete", 3)]


@pytest.mark.asyncio
async def test_picker_events_are_scoped_and_only_sent_for_new_outcomes(
    client: AsyncClient,
) -> None:
    if os.getenv("PICKPLOT_RUN_REDIS_TESTS") != "1":
        pytest.skip("Requires Redis pub/sub.")
    event, headers = saved_event(await picker_session(client))
    picker_cookie = client.cookies.get("pickplot_picker")
    assert picker_cookie
    other = await client.post(
        "/picker/login",
        headers=ORIGIN,
        data={
            "tenant": "retail",
            "email": "picker@example.com",
            "password": TEST_PASSWORD,
        },
    )
    assert other.status_code == 303
    other_cookie = client.cookies.get("pickplot_picker")
    assert other_cookie and other_cookie != picker_cookie
    client.cookies.set(
        "pickplot_picker", picker_cookie, domain="testserver.local", path="/picker"
    )

    async with (
        event_stream(picker_cookie) as owner,
        event_stream(other_cookie) as outsider,
    ):
        applied = await client.post("/picker/sync", headers=headers, json=event)
        assert applied.json()["status"] == "applied"
        received = await asyncio.wait_for(owner.get(), timeout=4)
        assert json.loads(received["text"]) == {"type": "picking.changed"}
        assert (
            await client.post("/picker/sync", headers=headers, json=event)
        ).json() == applied.json()
        for subscriber in (outsider, owner):
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(subscriber.get(), timeout=1.2)


@asynccontextmanager
async def event_stream(
    token: str, path: str = "/picker/events", cookie: str = "pickplot_picker"
) -> AsyncIterator[asyncio.Queue[Message]]:
    incoming: asyncio.Queue[Message] = asyncio.Queue()
    outgoing: asyncio.Queue[Message] = asyncio.Queue()
    scope: Scope = {
        "type": "websocket",
        "scheme": "ws",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [
            (b"host", b"testserver"),
            (b"origin", b"http://testserver"),
            (b"cookie", (cookie + "=" + token).encode()),
        ],
        "server": ("testserver", 80),
        "subprotocols": [],
    }
    await incoming.put({"type": "websocket.connect"})
    connection = asyncio.create_task(app(scope, incoming.get, outgoing.put))
    try:
        assert (await asyncio.wait_for(outgoing.get(), timeout=4))[
            "type"
        ] == "websocket.accept"
        ready = await asyncio.wait_for(outgoing.get(), timeout=4)
        assert json.loads(ready["text"]) == {"type": "ready"}
        yield outgoing
    finally:
        await incoming.put({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(connection, timeout=4)
