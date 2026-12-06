from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

Token = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9._:/-]{1,64}$")
]
StrategyName = Literal["discrete", "batch", "zone", "wave", "cluster"]


class PickingModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IncomingLine(PickingModel):
    sku: Token
    quantity: int = Field(strict=True, ge=1, le=100_000)


class IncomingOrder(PickingModel):
    external_ref: Token
    due_at: AwareDatetime | None = None
    priority: int = Field(default=0, strict=True, ge=0, le=100)
    lines: list[IncomingLine] = Field(min_length=1, max_length=500)


class IncomingOrders(PickingModel):
    orders: list[IncomingOrder] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def validate_batch(self) -> Self:
        if len({order.external_ref for order in self.orders}) != len(self.orders):
            raise ValueError("Order references must be unique in a request.")
        if sum(len(order.lines) for order in self.orders) > 500:
            raise ValueError("An ingestion request can contain at most 500 lines.")
        return self


class PickingConfiguration(PickingModel):
    strategy: StrategyName
    sequence_weight_fragile: bool = False
    tote_weight_g: int | None = Field(default=None, strict=True, ge=1, le=100_000_000)
    tote_cube_cm3: int | None = Field(default=None, strict=True, ge=1, le=1_000_000_000)
    rotation: Literal["fifo", "fefo"] = "fifo"
    require_cycle_count: bool = False
    manual_release: bool = False
    sla_risk_minutes: int = Field(default=60, strict=True, ge=1, le=1440)
    max_orders_per_batch: int | None = Field(default=None, strict=True, ge=1, le=200)
    cart_capacity_units: int | None = Field(default=None, strict=True, ge=1)

    @model_validator(mode="after")
    def validate_strategy(self) -> Self:
        if self.strategy in ("batch", "cluster") and self.max_orders_per_batch is None:
            raise ValueError("Batch and cluster picking require max_orders_per_batch.")
        if self.strategy in ("discrete", "zone") and (
            self.max_orders_per_batch is not None
            or self.cart_capacity_units is not None
        ):
            raise ValueError("Group limits apply to batch, wave, and cluster picking.")
        return self


class IngestionResult(PickingModel):
    order_ids: list[UUID]
    group_ids: list[UUID]
    task_count: int


class ClaimedTask(PickingModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    order_line_id: UUID
    location_id: UUID
    sku: str
    location_code: str
    order_ref: str
    sequence: int | None = None
    tote: str | None = None
    quantity: int


class Claim(PickingModel):
    group_id: UUID
    strategy: StrategyName
    tasks: list[ClaimedTask]
