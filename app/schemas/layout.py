from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

LocationCode = Annotated[
    str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Z0-9-]+$")
]


class LocationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    code: LocationCode
    x: int = Field(ge=0, le=100_000)
    y: int = Field(ge=0, le=100_000)
    level: int = Field(ge=0, le=1000)


class LocationView(LocationCreate):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    zone_id: UUID
    warehouse_id: UUID


class ZoneView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    warehouse_id: UUID
    code: str
    name: str


class WarehouseView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    location_pattern: str
    layout: dict[str, object]
    picking_strategy: str
    rules: dict[str, object]
