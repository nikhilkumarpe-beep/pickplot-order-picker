from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Mode = Literal["complete", "short", "substitute"]
Scan = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
]


class PickSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location: Scan
    item: Scan
    quantity: int = Field(ge=0, le=100_000)
    mode: Mode
    lot: Scan | None = None
    counted: int | None = Field(default=None, ge=0, le=100_000_000)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=240)] = (
        ""
    )


class PickConfirmation(BaseModel):
    task_id: UUID
    mode: Mode
    item: str
    quantity: int


class SubstitutionPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    substitutions: dict[Scan, list[Scan]] = Field(max_length=200)


class SyncEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    warehouse_id: UUID
    task_id: UUID
    scan: PickSubmission


class SyncResult(BaseModel):
    event_id: UUID
    status: Literal["applied", "conflict"]
    detail: str
    outcome: PickConfirmation | None = None


class OfflinePick(BaseModel):
    task: UUID
    location: str
    item: str
    quantity: int
    options: list[str]
    tote: str | None = None
    lot: str | None = None
    require_count: bool = False
