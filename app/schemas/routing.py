from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.layout import LocationCode

Algorithm = Literal["s_shape", "largest_gap", "ortools"]
AisleAxis = Literal["x", "y"]


class RoutingOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    algorithm: Algorithm = "ortools"
    aisle_axis: AisleAxis = "x"
    return_to_entry: bool = True


class RouteRequest(RoutingOptions):
    locations: list[LocationCode] = Field(min_length=1, max_length=200)


class RouteLeg(BaseModel):
    start: str
    end: str
    nodes: list[str]
    cost: float


class RouteResult(BaseModel):
    layout_revision: int
    algorithm: Algorithm
    solver_used: Algorithm
    pick_order: list[str]
    path: list[str]
    legs: list[RouteLeg]
    cost: float


class DistanceMatrix(BaseModel):
    rows: dict[str, dict[str, float]]

    def distance(self, source: str, target: str) -> float | None:
        return self.rows.get(source, {}).get(target)


class MatrixStatus(BaseModel):
    layout_revision: int
    terminals: int
