from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from app.schemas.picking import PickingModel, Token

Grams = Annotated[int, Field(strict=True, ge=1, le=100_000_000)]
Cube = Annotated[int, Field(strict=True, ge=1, le=1_000_000_000)]
ZoneCode = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)
]


class ItemProfile(PickingModel):
    weight_g: Grams | None = None
    cube_cm3: Cube | None = None
    fragile: bool = Field(default=False, strict=True)
    hazmat: bool = Field(default=False, strict=True)


class Conditions(PickingModel):
    sku: Token | None = None
    hazmat: bool | None = Field(default=None, strict=True)
    fragile: bool | None = Field(default=None, strict=True)
    minimum_units: int | None = Field(default=None, strict=True, ge=1, le=100_000)


class Actions(PickingModel):
    zone: ZoneCode | None = None
    priority: int | None = Field(default=None, strict=True, ge=0, le=100)
    deadline: Literal["same_day"] | None = None


class PickRule(PickingModel):
    name: str = Field(min_length=1, max_length=80)
    when: Conditions
    then: Actions


class RuleBook(PickingModel):
    items: dict[Token, ItemProfile] = Field(default_factory=dict, max_length=1000)
    rules: list[PickRule] = Field(default_factory=list, max_length=100)
