from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.layout import LocationCode

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Coordinate = Annotated[int, Field(ge=0, le=10_000)]
Floor = Annotated[int, Field(ge=-20, le=150)]
Pattern = Annotated[str, StringConstraints(min_length=1, max_length=120)]


class GraphModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GraphNode(GraphModel):
    id: Identifier
    x: Coordinate
    y: Coordinate
    floor: Floor
    location_code: LocationCode | None = None


class GraphEdge(GraphModel):
    source: Identifier
    target: Identifier
    bidirectional: bool
    kind: Literal["aisle", "stairs", "lift"]
    cost: float = Field(gt=0, le=100_000, allow_inf_nan=False)


class Area(GraphModel):
    id: Identifier
    kind: Literal["zone", "rack", "blocked"]
    label: str = Field(min_length=1, max_length=80)
    floor: Floor
    x: Coordinate
    y: Coordinate
    width: int = Field(ge=1, le=10_000)
    height: int = Field(ge=1, le=10_000)


class GraphLayout(GraphModel):
    grid: int = Field(ge=1, le=1000)
    entry: Identifier
    nodes: list[GraphNode] = Field(min_length=1, max_length=2000)
    edges: list[GraphEdge] = Field(max_length=8000)
    areas: list[Area] = Field(max_length=500)


class LayoutReport(GraphModel):
    errors: list[str]
    dead_ends: list[str]
    blocked_edges: list[str]


class LayoutDraft(GraphModel):
    pattern: Pattern
    graph: GraphLayout


class LayoutSave(LayoutDraft):
    revision: int = Field(ge=0)


class LayoutState(GraphModel):
    pattern: Pattern
    revision: int
    graph: GraphLayout | None
    registered_locations: list[str]


class LayoutImport(GraphModel):
    format: Literal["csv", "json"]
    content: str = Field(min_length=1, max_length=1_000_000)


class LayoutPreview(GraphModel):
    graph: GraphLayout
    report: LayoutReport


class PatternPreview(GraphModel):
    pattern: Pattern
    zone: str = Field(default="", max_length=12)
    aisle: str = Field(default="", max_length=12)
    bay: str = Field(default="", max_length=12)
    level: str = Field(default="", max_length=12)
