import os
from uuid import uuid4

import pytest
from conftest import TEST_PASSWORD
from httpx import AsyncClient, Response
from test_layout import login
from test_picking import order, warehouse


@pytest.mark.asyncio
async def test_security_headers_metrics_and_rate_budget(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if os.getenv("PICKPLOT_RUN_REDIS_TESTS") != "1":
        pytest.skip("Requires Redis.")
    root = await client.get("/")
    assert root.headers["x-frame-options"] == "DENY"
    assert "object-src 'none'" in root.headers["content-security-policy"]
    assert (
        "script-src 'self' 'unsafe-inline'"
        not in root.headers["content-security-policy"]
    )
    assert root.headers["permissions-policy"].startswith("camera=(self)")
    assert "strict-transport-security" not in root.headers
    monkeypatch.setenv("PICKPLOT_ORIGIN", "https://warehouse.example")
    assert (await client.get("/")).headers[
        "strict-transport-security"
    ] == "max-age=31536000"

    monkeypatch.setenv("PICKPLOT_METRICS_TOKEN", "test-scraper-credential")
    assert (await client.get("/metrics")).status_code == 403
    metrics = await client.get(
        "/metrics", headers={"Authorization": "Bearer test-scraper-credential"}
    )
    assert "pickplot_http_requests_total" in metrics.text
    response: Response | None = None
    for _ in range(16):
        response = await client.post(
            "/api/v1/auth/token",
            json={
                "tenant": "ecom",
                "email": "unknown@example.com",
                "password": TEST_PASSWORD,
            },
            headers={"X-Forwarded-For": str(uuid4())},
        )
    assert response is not None and response.status_code == 429
    assert 1 <= int(response.headers["retry-after"]) <= 60
    assert response.headers["cache-control"] == "no-store, private"


@pytest.mark.asyncio
async def test_cross_tenant_reads_and_writes_are_denied(client: AsyncClient) -> None:
    first = await login(client, "ecom", "admin")
    second = await login(client, "retail", "admin")
    picker = await login(client, "ecom", "picker")
    base = await warehouse(client, first)
    foreign = await warehouse(client, second)
    for suffix in (
        "/layout",
        "/inventory",
        "/inventory/adjustments",
        "/inventory/cycle-counts",
        "/inventory/replenishment",
        "/inventory/slotting",
    ):
        assert (await client.get(base + suffix, headers=second)).status_code == 404
    assert (await client.get(base + "/inventory", headers=picker)).status_code == 403
    original = (await client.get(base + "/inventory", headers=first)).json()
    payload = {
        "sku": "USB-C",
        "location": "C-A-01",
        "delta": 5,
        "reason": "isolation fixture",
    }
    assert (
        await client.post(base + "/inventory/adjustments", headers=second, json=payload)
    ).status_code == 404
    incoming = {"orders": [order("TENANT-ISOLATION", "USB-C", 1)]}
    assert (
        await client.post(
            base + "/orders/webhook",
            headers=second | {"Idempotency-Key": "scope-check"},
            json=incoming,
        )
    ).status_code == 404
    assert (
        await client.post(foreign + "/tasks/claim", headers=picker)
    ).status_code == 404
    assert (await client.get(base + "/inventory", headers=first)).json() == original


@pytest.mark.asyncio
async def test_cross_origin_sign_in_and_role_enforcement(client: AsyncClient) -> None:
    payload = {
        "tenant": "ecom",
        "email": "picker@example.com",
        "password": TEST_PASSWORD,
    }
    cross = await client.post(
        "/picker/login", data=payload, headers={"Origin": "https://foreign.example"}
    )
    assert cross.status_code == 403 and "set-cookie" not in cross.headers
    denied = await client.post(
        "/supervisor/login", data=payload, headers={"Origin": "http://testserver"}
    )
    assert denied.status_code == 200 and "set-cookie" not in denied.headers
    allowed = await client.post(
        "/picker/login", data=payload, headers={"Origin": "http://testserver"}
    )
    assert allowed.status_code == 303
    cookie = allowed.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
