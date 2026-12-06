import os
from itertools import pairwise
from pathlib import Path
from uuid import UUID

import pytest
from httpx import AsyncClient
from hypothesis import given, settings
from hypothesis import strategies as st
from redis.asyncio import Redis
from test_layout import login

from app.repositories.route_cache import DistanceCache, cache_key
from app.schemas.graph import Area, GraphEdge, GraphLayout, GraphNode
from app.schemas.routing import Algorithm, RouteRequest
from app.services.errors import InvalidConfiguration
from app.services.route_solver import route
from app.services.routing_graph import compile_layout, precompute
from scripts.benchmark_routing import ALGORITHMS, warehouse


@given(
    aisles=st.integers(min_value=2, max_value=6).map(lambda n: n * 2),
    bays=st.integers(min_value=2, max_value=7),
    indices=st.lists(st.integers(min_value=0, max_value=150), min_size=1, max_size=15),
    closed=st.booleans(),
)
@settings(max_examples=18, deadline=None)
def test_all_solvers_visit_every_pick_once_on_valid_directed_edges(
    aisles: int,
    bays: int,
    indices: list[int],
    closed: bool,
) -> None:
    layout = compile_layout(warehouse(aisles, bays))
    locations = sorted(layout.codes)
    requested = [locations[index % len(locations)] for index in indices]
    matrix = precompute(layout)
    observed = {}
    for algorithm in ALGORITHMS:
        result = route(
            layout,
            matrix,
            1,
            RouteRequest(
                locations=requested, algorithm=algorithm, return_to_entry=closed
            ),
        )
        observed[algorithm] = result.cost
        assert len(result.pick_order) == len(set(requested))
        assert set(result.pick_order) == set(requested)
        assert result.path[0] == layout.entry
        if closed:
            assert result.path[-1] == layout.entry
        expected_pick_nodes = [layout.codes[code] for code in result.pick_order]
        assert [
            leg.end for leg in result.legs[: len(expected_pick_nodes)]
        ] == expected_pick_nodes
        assert all(
            layout.network.has_edge(source, target)
            for source, target in pairwise(result.path)
        )
        assert result.cost == pytest.approx(
            sum(
                layout.network[source][target]["weight"]
                for source, target in pairwise(result.path)
            )
        )

    assert observed["ortools"] <= min(observed["s_shape"], observed["largest_gap"])


def cross_floor() -> GraphLayout:
    path = (
        Path(__file__).resolve().parents[1] / "app" / "static" / "layout-example.json"
    )
    return GraphLayout.model_validate_json(path.read_text())


@pytest.mark.parametrize("algorithm", ALGORITHMS)
def test_open_route_respects_one_way_asymmetry_and_lifts(algorithm: Algorithm) -> None:
    layout = cross_floor()
    layout.edges[0].bidirectional = False
    prepared = compile_layout(layout)
    matrix = precompute(prepared)
    assert matrix.distance("entry", "upper") == 46
    assert matrix.distance("upper", "entry") is None
    with pytest.raises(InvalidConfiguration, match="no permitted return"):
        route(
            prepared, matrix, 1, RouteRequest(locations=["C-B-01"], algorithm=algorithm)
        )
    result = route(
        prepared,
        matrix,
        1,
        RouteRequest(
            locations=["C-B-01", "C-A-01"], algorithm=algorithm, return_to_entry=False
        ),
    )
    assert result.path == ["entry", "lower", "upper"]
    assert result.cost == 46


def test_shortest_route_avoids_a_blocked_shortcut() -> None:
    layout = GraphLayout(
        grid=1,
        entry="entry",
        nodes=[
            GraphNode(id="entry", x=0, y=0, floor=0),
            GraphNode(id="a", x=0, y=10, floor=0),
            GraphNode(id="b", x=10, y=10, floor=0),
            GraphNode(id="pick", x=10, y=0, floor=0, location_code="A-01"),
        ],
        edges=[
            GraphEdge(source=a, target=b, kind="aisle", cost=1, bidirectional=True)
            for a, b in [("entry", "pick"), ("entry", "a"), ("a", "b"), ("b", "pick")]
        ],
        areas=[
            Area(
                id="spill",
                kind="blocked",
                label="Spill",
                x=4,
                y=0,
                floor=0,
                width=2,
                height=2,
            )
        ],
    )
    compiled = compile_layout(layout)
    for algorithm in ALGORITHMS:
        result = route(
            compiled,
            precompute(compiled),
            1,
            RouteRequest(
                locations=["A-01"],
                algorithm=algorithm,
                return_to_entry=False,
            ),
        )
        assert result.path == ["entry", "a", "b", "pick"]


@pytest.mark.asyncio
async def test_group_route_roles_revision_and_cached_matrix(
    client: AsyncClient,
) -> None:
    admin = await login(client, "ecom", "admin")
    picker = await login(client, "ecom", "picker")
    outsider = await login(client, "retail", "admin")
    warehouse = (await client.get("/api/v1/warehouses", headers=admin)).json()[0]
    base = f"/api/v1/warehouses/{warehouse['id']}"
    get_identity = await client.get("/api/v1/auth/me", headers=admin)
    tenant_id = UUID(get_identity.json()["tenant_id"])
    layout = cross_floor()
    data = {
        "pattern": warehouse["location_pattern"],
        "revision": 0,
        "graph": layout.model_dump(),
    }
    assert (
        await client.put(base + "/layout", json=data, headers=admin)
    ).status_code == 200
    assert (await client.post(base + "/routing/matrix", headers=admin)).json() == {
        "layout_revision": 1,
        "terminals": 3,
    }
    ingestion = await client.post(
        base + "/orders/webhook",
        headers=admin | {"Idempotency-Key": "route-group"},
        json={
            "orders": [
                {"external_ref": "ROUTE-01", "lines": [{"sku": "USB-C", "quantity": 2}]}
            ]
        },
    )
    assert ingestion.status_code == 201, ingestion.text
    group = ingestion.json()["group_ids"][0]
    group_route = base + f"/pick-groups/{group}/route"
    assert (await client.post(group_route, json={}, headers=picker)).status_code == 404
    assert (
        await client.post(group_route, json={}, headers=outsider)
    ).status_code == 404
    assert (await client.post(base + "/tasks/claim", headers=picker)).status_code == 200
    solved = (await client.post(group_route, json={}, headers=picker)).json()
    assert solved["layout_revision"] == 1 and solved["cost"] == 32
    layout.edges[0].cost = 22
    data = data | {"revision": 1, "graph": layout.model_dump()}
    assert (
        await client.put(base + "/layout", json=data, headers=admin)
    ).status_code == 200
    new = (await client.post(group_route, json={}, headers=picker)).json()
    assert new["layout_revision"] == 2 and new["cost"] == 44
    if os.getenv("PICKPLOT_RUN_REDIS_TESTS") == "1":
        async with Redis.from_url(os.environ["REDIS_URL"]) as redis:
            cache = DistanceCache(redis)
            former = await cache.get(cache_key(tenant_id, UUID(warehouse["id"]), 1))
            latest = await cache.get(cache_key(tenant_id, UUID(warehouse["id"]), 2))
            assert former and latest
            assert former.distance("entry", "lower") == 16
            assert latest.distance("entry", "lower") == 22


def test_entry_location_is_picked_once_and_incompatible_branches_are_rejected() -> None:
    layout = cross_floor()
    layout.nodes[0].location_code = "C-A-02"
    original = compile_layout(layout)
    for algorithm in ALGORITHMS:
        one_stop = route(
            original,
            precompute(original),
            1,
            RouteRequest(locations=["C-A-02", "C-A-02"], algorithm=algorithm),
        )
        assert one_stop.pick_order == ["C-A-02"]
        assert one_stop.path == ["entry"] and one_stop.legs == []

    layout.nodes[2].floor = 0
    layout.nodes[2].y = 240
    layout.edges[0].bidirectional = False
    layout.edges[1] = GraphEdge(
        source="entry", target="upper", kind="aisle", cost=20, bidirectional=False
    )
    compiled = compile_layout(layout)
    with pytest.raises(InvalidConfiguration, match="incompatible branches"):
        route(
            compiled,
            precompute(compiled),
            2,
            RouteRequest(locations=["C-A-01", "C-B-01"], return_to_entry=False),
        )
