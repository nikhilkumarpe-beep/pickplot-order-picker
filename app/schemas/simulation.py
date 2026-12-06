from datetime import date, datetime
from uuid import UUID

from pydantic import Field, model_validator

from app.schemas.picking import PickingModel, StrategyName


class Scenario(PickingModel):
    label: str = Field(min_length=1, max_length=50)
    strategy: StrategyName
    pickers: int = Field(strict=True, ge=1, le=100)
    max_orders_per_group: int = Field(default=6, strict=True, ge=1, le=30)
    release_seconds: int = Field(default=300, strict=True, ge=0, le=7200)
    meters_per_second: float = Field(default=1.2, gt=0, le=5, allow_inf_nan=False)
    tote_setup_seconds: float = Field(default=4, ge=0, le=60, allow_inf_nan=False)
    pick_seconds: float = Field(default=12, ge=1, le=600, allow_inf_nan=False)


class SimulationRequest(PickingModel):
    day: date
    scenarios: list[Scenario] = Field(min_length=2, max_length=5)
    meters_per_coordinate: float = Field(default=1, gt=0, le=100, allow_inf_nan=False)
    meters_per_floor: float = Field(default=3, gt=0, le=30, allow_inf_nan=False)

    @model_validator(mode="after")
    def labels(self) -> "SimulationRequest":
        if len(
            {scenario.label.strip().casefold() for scenario in self.scenarios}
        ) != len(self.scenarios):
            raise ValueError("Comparison labels must be distinct.")
        return self


class ReplayStop(PickingModel):
    location: str
    zone: str
    # The same order line can have several allocated stops.
    line: str


class ReplayOrder(PickingModel):
    ref: str
    arrival_seconds: float = Field(ge=0, lt=86_400)
    due_seconds: float | None = None
    priority: int
    stops: list[ReplayStop] = Field(min_length=1, max_length=500)


class SimulationMetrics(PickingModel):
    label: str
    strategy: StrategyName
    pickers: int
    orders_completed: int
    lines_completed: int
    orders_per_hour: float
    distance_m: float
    sla_misses: int
    sla_eligible_orders: int
    unfinished_orders: int


class SimulationView(PickingModel):
    id: UUID
    layout_revision: int
    status: str
    created_at: datetime
    request: SimulationRequest
    results: list[SimulationMetrics] | None
    error: str | None
