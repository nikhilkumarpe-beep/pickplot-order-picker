import asyncio
import json
import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from sqlalchemy import delete, select
from test_domain import configuration

from pickplot.db import TenantRow, WarehouseRow, engine, sessions
from pickplot.repository import TenantRepository, digest
from pickplot.service import TenantService

BASE_URL = os.getenv("PICKPLOT_TEST_URL", "")


async def provision() -> tuple[str, str]:
    async with sessions.begin() as database:
        tenants = TenantService(TenantRepository(database))
        return tenants.provision("Warehouse owner"), tenants.provision(
            "Warehouse neighbour"
        )


async def remove_tenants(keys: tuple[str, str]) -> None:
    async with sessions.begin() as database:
        tenant_ids = select(TenantRow.id).where(
            TenantRow.key_digest.in_([digest(key) for key in keys])
        )
        await database.execute(
            delete(WarehouseRow).where(WarehouseRow.tenant_id.in_(tenant_ids))
        )
        await database.execute(delete(TenantRow).where(TenantRow.id.in_(tenant_ids)))


@pytest.fixture
def tenants() -> Iterator[tuple[str, str]]:
    with asyncio.Runner() as runner:
        keys = runner.run(provision())
        try:
            yield keys
        finally:
            runner.run(remove_tenants(keys))
            runner.run(engine.dispose())


def request(
    path: str,
    method: str = "GET",
    key: str | None = None,
    body: object = None,
) -> tuple[int, object]:
    headers = {"Content-Type": "application/json"}
    if key is not None:
        headers["Authorization"] = "Bearer " + key
    req = Request(
        BASE_URL.rstrip("/") + path,
        method=method,
        headers=headers,
        data=json.dumps(body).encode() if body is not None else None,
    )
    try:
        with urlopen(req, timeout=5) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        with error:
            return error.code, json.load(error)


@pytest.mark.skipif(
    not BASE_URL or not os.getenv("DATABASE_URL"),
    reason="Requires a dedicated PostgreSQL test deployment.",
)
def test_cross_tenant_isolation_and_revision_conflict(tenants: tuple[str, str]) -> None:
    owner, other = tenants
    assert request("/warehouses")[0] == 401
    config = configuration().model_dump()
    code, row = request("/warehouses", "POST", owner, config)
    assert code == 201 and isinstance(row, dict)
    path = "/warehouses/" + str(row["id"])
    revision = {"revision": 1, "config": config}
    route = {"start": "A-01", "stops": ["A-02"]}
    assert request("/warehouses", key=other) == (200, [])
    assert request(path, key=other)[0] == 404
    assert request(path, "PUT", other, revision)[0] == 404
    assert request(path + "/routes", "POST", other, route)[0] == 404
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda _: request(path, "PUT", owner, revision)[0], range(2))
        )
    assert sorted(results) == [200, 409]
    status, plan = request(path + "/routes", "POST", owner, route)
    assert status == 200 and isinstance(plan, dict)
    assert plan["revision"] == 2
    assert plan["path"] == ["A-01", "B-01", "A-02", "A-01"]
