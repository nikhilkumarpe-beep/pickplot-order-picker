from datetime import date, datetime
from uuid import UUID

from pydantic import ConfigDict, Field, model_validator

from app.schemas.picking import PickingModel, Token


class Adjustment(PickingModel):
    sku: Token
    location: Token
    lot: Token | None = None
    expires_on: date | None = None
    delta: int = Field(strict=True, ge=-1_000_000, le=1_000_000)
    reason: str = Field(min_length=1, max_length=240)

    @model_validator(mode="after")
    def valid_adjustment(self) -> "Adjustment":
        if (
            not self.delta
            or not self.reason.strip()
            or (self.expires_on and not self.lot)
        ):
            raise ValueError(
                "Provide a nonzero adjustment, reason, and a lot for expiring stock."
            )
        return self


class StockState(PickingModel):
    id: UUID
    location: str
    sku: str
    lot: str | None
    expires_on: date | None
    on_hand: int
    reserved: int


class MinMax(PickingModel):
    sku: Token
    source: Token
    target: Token
    minimum: int = Field(strict=True, ge=0, le=1_000_000)
    maximum: int = Field(strict=True, ge=1, le=1_000_000)

    @model_validator(mode="after")
    def bands(self) -> "MinMax":
        if self.minimum >= self.maximum or self.source == self.target:
            raise ValueError("Minimum must be below maximum and bins must differ.")
        return self


class Policies(PickingModel):
    policies: list[MinMax] = Field(max_length=100)


class ReplenishmentView(PickingModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")
    id: UUID
    sku_id: UUID
    source_id: UUID
    target_id: UUID
    quantity: int
    created_at: datetime
    closed_at: datetime | None


class CountView(PickingModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")
    task_id: UUID
    stock_id: UUID
    worker_id: UUID
    expected: int
    counted: int
    counted_at: datetime


class AdjustmentView(PickingModel):
    id: UUID
    worker_id: UUID | None
    occurred_at: datetime
    details: dict[str, object]
