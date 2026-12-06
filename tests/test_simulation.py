import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from arq.worker import Worker
from httpx import AsyncClient
from test_layout import login
from test_picking import warehouse

from app.jobs import deserialize, redis_settings, serialize, shutdown, simulate, startup
from app.schemas.graph import GraphLayout
from app.schemas.simulation import ReplayOrder, ReplayStop, Scenario, SimulationRequest
from app.services.simulator import run_comparison


def test_picker_capacity_changes_sla_and_batch_reuses_travel() -> None:
    graph = GraphLayout.model_validate(
        {
            "entry": "entry",
            "grid": 1,
            "areas": [],
            "nodes": [
                {"id": "entry", "x": 0, "y": 0, "floor": 0},
                {"id": "stop", "x": 10, "y": 0, "floor": 0, "location_code": "A"},
            ],
            "edges": [
                {
                    "source": "entry",
                    "target": "stop",
                    "bidirectional": True,
                    "kind": "aisle",
                    "cost": 10,
                }
            ],
        }
    )
    orders = [
        ReplayOrder(
            ref=ref,
            arrival_seconds=0,
            due_seconds=25,
            priority=0,
            stops=[ReplayStop(location="A", zone="Z", line=ref)],
        )
        for ref in ("1", "2")
    ]
    request = SimulationRequest(
        day=datetime.now(UTC).date(),
        scenarios=[
            Scenario(
                label="One",
                strategy="discrete",
                pickers=1,
                meters_per_second=1,
                pick_seconds=10,
            ),
            Scenario(
                label="Two",
                strategy="discrete",
                pickers=2,
                meters_per_second=1,
                pick_seconds=10,
            ),
            Scenario(
                label="Batch",
                strategy="batch",
                pickers=1,
                meters_per_second=1,
                pick_seconds=10,
                release_seconds=0,
            ),
        ],
    )
    baseline, increased, batch = run_comparison(graph, 1, orders, request)
    assert [result.orders_completed for result in (baseline, increased, batch)] == [
        2,
        2,
        2,
    ]
    assert (baseline.sla_misses, increased.sla_misses, batch.sla_misses) == (1, 0, 1)
    assert (baseline.distance_m, increased.distance_m, batch.distance_m) == (40, 40, 20)


@pytest.mark.asyncio
async def test_arq_runs_layout_snapshot_and_preserves_tenant_scope(
    client: AsyncClient,
) -> None:
    if os.getenv("PICKPLOT_RUN_REDIS_TESTS") != "1":
        pytest.skip("Requires Redis.")
    admin = await login(client, "ecom", "admin")
    other = await login(client, "retail", "admin")
    picker = await login(client, "ecom", "picker")
    base = await warehouse(client, admin)
    layout = await client.get(base + "/layout", headers=admin)
    graph = json.loads(Path("app/static/layout-example.json").read_text())
    saved = await client.put(
        base + "/layout",
        headers=admin,
        json={
            "revision": 1,
            "pattern": layout.json()["pattern"],
            "graph": graph,
        },
    )
    assert saved.status_code == 200, saved.text
    payload = {
        "day": str(datetime.now(UTC).date()),
        "scenarios": [
            {"label": "Baseline", "strategy": "discrete", "pickers": 1},
            {"label": "Comparison", "strategy": "cluster", "pickers": 3},
        ],
    }
    submit = await client.post(base + "/simulations", headers=admin, json=payload)
    assert submit.status_code == 202, submit.text
    url = base + "/simulations/" + submit.json()["id"]
    assert (await client.get(url, headers=other)).status_code == 404
    assert (await client.get(url, headers=picker)).status_code == 403
    worker = Worker(
        functions=[simulate],
        burst=True,
        poll_delay=0.05,
        redis_settings=redis_settings(),
        on_startup=startup,
        on_shutdown=shutdown,
        handle_signals=False,
        job_serializer=serialize,
        job_deserializer=deserialize,
        keep_result=0,
    )
    try:
        await worker.async_run()
        assert worker.jobs_complete == 1 and worker.jobs_failed == 0
    finally:
        await worker.close()
    result = (await client.get(url, headers=admin)).json()
    assert result["status"] == "completed", result
    assert result["layout_revision"] == 2 and len(result["results"]) == 2
    assert all(
        row["orders_completed"] == 1 and row["distance_m"] == 320
        for row in result["results"]
    )
