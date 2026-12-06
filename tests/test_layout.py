from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
import pytest
from conftest import TEST_PASSWORD, TEST_SECRET
from httpx import AsyncClient
from sqlalchemy import URL, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import AuditLog, Location, Warehouse, Worker
from app.services.errors import InvalidConfiguration
from app.services.naming import location_rule


def test_location_patterns() -> None:
    assert location_rule("R-{D:2}-{D:3}-{D:1}").fullmatch("R-03-108-2")
    assert location_rule("{L:2}-{D:3}-{L:1}").fullmatch("FZ-008-A")
    assert not location_rule("C-{L:1}-{D:2}").fullmatch("C-A-001")
    with pytest.raises(InvalidConfiguration):
        location_rule("(.*)+")


async def login(client: AsyncClient, tenant: str, role: str) -> dict[str, str]:
    result = await client.post(
        "/api/v1/auth/token",
        json={
            "tenant": tenant,
            "email": f"{role}@example.com",
            "password": TEST_PASSWORD,
        },
    )
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + str(result.json()["access_token"])}


@pytest.mark.asyncio
async def test_all_seed_layouts_are_tenant_scoped(client: AsyncClient) -> None:
    for tenant, count, strategy in (
        ("ecom", 4, "discrete"),
        ("retail", 288, "batch"),
        ("coldchain", 16, "zone"),
    ):
        headers = await login(client, tenant, "picker")
        current = await client.get("/api/v1/auth/me", headers=headers)
        assert current.json()["role"] == "picker"
        warehouses = (await client.get("/api/v1/warehouses", headers=headers)).json()
        assert len(warehouses) == 1 and warehouses[0]["picking_strategy"] == strategy
        locations = await client.get(
            f"/api/v1/warehouses/{warehouses[0]['id']}/locations", headers=headers
        )
        assert locations.status_code == 200 and len(locations.json()) == count


@pytest.mark.asyncio
async def test_role_configuration_and_audit(client: AsyncClient, postgres: URL) -> None:
    admin = await login(client, "ecom", "admin")
    supervisor = await login(client, "ecom", "supervisor")
    picker = await login(client, "ecom", "picker")
    outsider = await login(client, "retail", "admin")
    home = (await client.get("/api/v1/warehouses", headers=admin)).json()[0]
    warehouse = "/api/v1/warehouses/" + home["id"]
    zone = (await client.get(warehouse + "/zones", headers=admin)).json()[0]
    endpoint = f"{warehouse}/zones/{zone['id']}/locations"
    body = {"code": "C-A-99", "x": 2, "y": 3, "level": 0}
    assert (await client.get(warehouse, headers=outsider)).status_code == 404
    assert (await client.post(endpoint, headers=outsider, json=body)).status_code == 404
    assert (await client.post(endpoint, headers=picker, json=body)).status_code == 403
    assert (
        await client.post(endpoint, headers=admin, json=body | {"code": "R-99"})
    ).status_code == 422
    created = await client.post(endpoint, headers=supervisor, json=body)
    assert created.status_code == 201, created.text
    assert (await client.post(endpoint, headers=admin, json=body)).status_code == 409
    engine = create_async_engine(postgres)
    try:
        async with async_sessionmaker(engine).begin() as session:
            audits = await session.scalars(
                select(AuditLog).where(AuditLog.entity_id == UUID(created.json()["id"]))
            )
            assert audits.one().action == "location.created"
            outside = (
                await session.scalars(select(Warehouse).where(Warehouse.code == "RDC"))
            ).one()
            session.add(
                Location(
                    tenant_id=outside.tenant_id,
                    warehouse_id=UUID(home["id"]),
                    zone_id=UUID(zone["id"]),
                    code="C-B-98",
                    x=0,
                    y=0,
                    level=0,
                )
            )
            with pytest.raises(IntegrityError) as error:
                await session.flush()
            assert getattr(error.value.orig, "sqlstate", None) == "23503"
            await session.rollback()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_rejects_forged_expired_and_disabled_identity(
    client: AsyncClient, postgres: URL
) -> None:
    assert (await client.get("/api/v1/warehouses")).status_code == 401
    headers = await login(client, "ecom", "admin")
    key = headers["Authorization"].split()[1]
    claims = jwt.decode(key, TEST_SECRET, algorithms=["HS256"], audience="pickplot-api")
    forged = jwt.encode(
        claims, "a-different-test-signing-key-of-32-bytes", algorithm="HS256"
    )
    expired = jwt.encode(
        dict(claims, exp=datetime.now(UTC) - timedelta(seconds=1)),
        TEST_SECRET,
        algorithm="HS256",
    )
    for token in (forged, expired):
        assert (
            await client.get(
                "/api/v1/auth/me", headers={"Authorization": "Bearer " + token}
            )
        ).status_code == 401
    engine = create_async_engine(postgres)
    try:
        async with async_sessionmaker(engine).begin() as session:
            worker = await session.get(Worker, UUID(claims["sub"]))
            assert worker is not None
            worker.active = False
        assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401
    finally:
        await engine.dispose()
