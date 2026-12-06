import pytest
from pydantic import ValidationError

from pickplot.domain import (
    Edge,
    LocationFormat,
    RouteRequest,
    Rules,
    Segment,
    Warehouse,
    plan,
)


def configuration() -> Warehouse:
    return Warehouse(
        name="Distribution centre",
        location_format=LocationFormat(
            separator="-",
            segments=[
                Segment(alphabet="letters", width=1),
                Segment(alphabet="digits", width=2),
            ],
        ),
        locations=["A-01", "A-02", "B-01"],
        edges=[
            Edge(source="A-01", target="A-02", cost=6, bidirectional=True),
            Edge(source="A-01", target="B-01", cost=2, bidirectional=True),
            Edge(source="B-01", target="A-02", cost=2, bidirectional=False),
        ],
        strategy="nearest_next",
        rules=Rules(max_stops=10, return_to_start=True),
    )


def test_uses_cost_and_respects_directions() -> None:
    request = RouteRequest(start="A-01", stops=["A-02", "B-01"])
    result = plan(configuration(), request)
    assert result.path == ["A-01", "B-01", "A-02", "A-01"]
    assert result.pick_order == ["B-01", "A-02"]
    assert result.cost == 10


def test_listed_order() -> None:
    config = configuration()
    config.strategy = "listed_order"
    config.rules.return_to_start = False
    result = plan(config, RouteRequest(start="A-01", stops=["A-02", "B-01"]))
    assert result.pick_order == ["A-02", "B-01"]
    assert result.cost == 12


def test_rejects_unreachable_return() -> None:
    config = configuration()
    config.edges = [config.edges[2]]
    with pytest.raises(ValueError, match="No route from A-02 to B-01"):
        plan(config, RouteRequest(start="B-01", stops=["A-02"]))


def test_validates_formats_and_duplicate_edges() -> None:
    config = configuration()
    invalid = config.model_dump()
    invalid["locations"] = [*config.locations, "ABC"]
    with pytest.raises(ValidationError, match="configured format"):
        Warehouse.model_validate(invalid)
    invalid = config.model_dump()
    invalid["edges"].append(invalid["edges"][0])
    with pytest.raises(ValidationError, match="Duplicate"):
        Warehouse.model_validate(invalid)
