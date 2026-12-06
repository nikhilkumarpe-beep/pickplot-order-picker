from pathlib import Path

import networkx as nx
import pytest
from httpx import AsyncClient
from test_layout import login

from app.schemas.graph import (
    Area,
    GraphEdge,
    GraphLayout,
    GraphNode,
    LayoutImport,
    PatternPreview,
)
from app.services.errors import InvalidConfiguration
from app.services.graph import graph
from app.services.layout_import import parse_import
from app.services.naming import location_rule, preview_code

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


def example() -> GraphLayout:
    return GraphLayout.model_validate_json((STATIC / "layout-example.json").read_text())


def test_weighted_direction_and_floor_connections() -> None:
    layout = example()
    layout.edges[0].bidirectional = False
    result = graph(layout)
    assert result.report.errors == []
    assert result.report.dead_ends == ["upper"]
    assert (
        nx.shortest_path_length(result.network, "entry", "upper", weight="weight") == 46
    )
    assert not nx.has_path(result.network, "upper", "entry")
    layout.nodes[2].x += 1
    assert any("aligned stairs/lift" in issue for issue in graph(layout).report.errors)


def test_blocking_crossed_aisle_is_floor_specific() -> None:
    layout = example()
    layout.areas = [
        Area(
            id="spill",
            kind="blocked",
            label="Spill",
            floor=1,
            x=220,
            y=112,
            width=20,
            height=20,
        )
    ]
    assert graph(layout).report.errors == []
    layout.areas[0].floor = 0
    result = graph(layout)
    assert not result.network.has_edge("entry", "lower")
    assert result.report.blocked_edges == ["entry → lower"]
    assert result.report.errors == [
        "Location C-A-01 is unreachable from the entry.",
        "Location C-B-01 is unreachable from the entry.",
    ]
    layout.areas[0].x = 149
    assert "Entry must be a known, unblocked node." in graph(layout).report.errors


def test_one_way_sink_and_duplicate_nodes_or_edges() -> None:
    layout = GraphLayout(
        grid=1,
        entry="A",
        areas=[],
        nodes=[
            GraphNode(id="A", x=0, y=0, floor=0),
            GraphNode(id="B", x=1, y=0, floor=0),
            GraphNode(id="C", x=2, y=0, floor=0),
        ],
        edges=[
            GraphEdge(
                source="A", target="B", kind="aisle", cost=1, bidirectional=False
            ),
            GraphEdge(
                source="A", target="C", kind="aisle", cost=1, bidirectional=False
            ),
            GraphEdge(
                source="C", target="B", kind="aisle", cost=1, bidirectional=False
            ),
        ],
    )
    assert graph(layout).report.dead_ends == ["B"]
    layout.nodes.append(layout.nodes[0])
    layout.edges.append(layout.edges[0])
    assert graph(layout).report.errors == [
        "Node IDs must be unique.",
        "A → B duplicates a travel direction.",
    ]


def test_imports_match_and_invalid_files_fail() -> None:
    csv_data = (STATIC / "layout-example.csv").read_text()
    assert parse_import(LayoutImport(format="csv", content=csv_data)) == example()
    assert (
        parse_import(
            LayoutImport(
                format="json", content=(STATIC / "layout-example.json").read_text()
            )
        )
        == example()
    )
    with pytest.raises(InvalidConfiguration, match="true or false"):
        parse_import(
            LayoutImport(format="csv", content=csv_data.replace("true", "perhaps"))
        )
    with pytest.raises(InvalidConfiguration, match="Invalid layout"):
        parse_import(LayoutImport(format="json", content='{"grid":0}'))


def test_named_pattern_builder() -> None:
    pattern = "{zone}-{aisle:02}-{bay:02}-{level}"
    values = PatternPreview(pattern=pattern, zone="ch", aisle="2", bay="9", level="1")
    assert preview_code(values) == "CH-02-09-1"
    assert location_rule(pattern).fullmatch("CH-02-09-1")
    assert not location_rule(pattern).fullmatch("CH-2-09-1")
    with pytest.raises(InvalidConfiguration, match="appear once"):
        location_rule("{zone}-{zone}")
    with pytest.raises(InvalidConfiguration, match="Invalid value"):
        preview_code(values.model_copy(update={"aisle": "123"}))


@pytest.mark.asyncio
async def test_layout_api_import_revision_and_permissions(client: AsyncClient) -> None:
    admin = await login(client, "ecom", "admin")
    picker = await login(client, "ecom", "picker")
    other = await login(client, "retail", "admin")
    home = (await client.get("/api/v1/warehouses", headers=admin)).json()[0]
    endpoint = f"/api/v1/warehouses/{home['id']}/layout"
    initial = (await client.get(endpoint, headers=admin)).json()
    assert initial["graph"]["entry"] == "entrance" and initial["revision"] == 1
    assert (await client.get(endpoint, headers=other)).status_code == 404
    document = (STATIC / "layout-example.csv").read_text()
    imported = await client.post(
        endpoint + "/import", headers=admin, json={"format": "csv", "content": document}
    )
    assert imported.status_code == 200 and imported.json()["report"]["errors"] == []
    data = {
        "pattern": initial["pattern"],
        "revision": 1,
        "graph": imported.json()["graph"],
    }
    assert (await client.put(endpoint, headers=picker, json=data)).status_code == 403
    bad = data | {"pattern": "{zone}-{aisle:03}"}
    assert (await client.put(endpoint, headers=admin, json=bad)).status_code == 422
    saved = await client.put(endpoint, headers=admin, json=data)
    assert saved.status_code == 200, saved.text
    assert saved.json()["revision"] == 2
    assert (await client.get(endpoint, headers=picker)).json()["graph"] == data["graph"]
    assert (await client.put(endpoint, headers=admin, json=data)).status_code == 409
