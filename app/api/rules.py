from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import Response
from pydantic import ValidationError

from app.api.dependencies import Auth, Database
from app.api.picker_web import render, token_for
from app.api.supervisor import COOKIE, manager, response_to, verified_request
from app.models import Role
from app.repositories.picking import PickingRepository
from app.schemas.auth import Identity
from app.schemas.picking import IncomingLine
from app.schemas.rules import Actions, Conditions, ItemProfile, PickRule
from app.services.rule_admin import RuleAdmin

router = APIRouter(prefix="/supervisor/{warehouse}/rules", include_in_schema=False)
Choice = Literal["", "yes", "no"]


def boolean(value: Choice) -> bool | None:
    return None if not value else value == "yes"


async def admin(request: Request, auth: Auth) -> Identity:
    user = await manager(request, auth)
    if user.role != Role.ADMIN:
        raise HTTPException(403, "Admin role required.")
    return user


async def page(
    request: Request, repository: PickingRepository, preview: Actions | None = None
) -> Response:
    return render(
        request,
        "supervisor/rules.html",
        book=await RuleAdmin(repository).book(),
        zones=await repository.zones(),
        warehouse=repository.warehouse_id,
        csrf=token_for(request.cookies.get(COOKIE, "")),
        preview=preview,
    )


@router.get("")
async def home(
    request: Request, auth: Auth, session: Database, warehouse: UUID
) -> Response:
    user = await admin(request, auth)
    return await page(request, PickingRepository(session, user.tenant_id, warehouse))


@router.post("")
async def save(
    request: Request,
    auth: Auth,
    session: Database,
    warehouse: UUID,
    csrf: Annotated[str, Form(max_length=64)],
    name: Annotated[str, Form(min_length=1, max_length=80)],
    sku: Annotated[str, Form(max_length=64)] = "",
    hazmat: Annotated[Choice, Form()] = "",
    fragile: Annotated[Choice, Form()] = "",
    minimum_units: Annotated[int | None, Form(ge=1, le=100_000)] = None,
    zone: Annotated[str, Form(max_length=40)] = "",
    priority: Annotated[int | None, Form(ge=0, le=100)] = None,
    same_day: Annotated[bool, Form()] = False,
    preview_sku: Annotated[str, Form(max_length=64)] = "",
    preview_quantity: Annotated[int | None, Form(ge=1, le=100_000)] = None,
) -> Response:
    verified_request(request, csrf)
    user = await admin(request, auth)
    repository = PickingRepository(session, user.tenant_id, warehouse)
    try:
        rule = PickRule(
            name=name.strip(),
            when=Conditions(
                sku=sku or None,
                hazmat=boolean(hazmat),
                fragile=boolean(fragile),
                minimum_units=minimum_units,
            ),
            then=Actions(
                zone=zone or None,
                priority=priority,
                deadline="same_day" if same_day else None,
            ),
        )
        if preview_sku:
            result = await RuleAdmin(repository).preview(
                IncomingLine(sku=preview_sku, quantity=preview_quantity or 1), rule
            )
            return await page(request, repository, result)
    except ValidationError as error:
        raise HTTPException(422, error.errors(include_input=False)[0]["msg"]) from None
    await RuleAdmin(repository).add(rule, user.id)
    return response_to(f"/supervisor/{warehouse}/rules")


@router.post("/delete")
async def delete(
    request: Request,
    auth: Auth,
    session: Database,
    warehouse: UUID,
    csrf: Annotated[str, Form(max_length=64)],
    name: Annotated[str, Form(min_length=1, max_length=80)],
) -> Response:
    verified_request(request, csrf)
    user = await admin(request, auth)
    await RuleAdmin(PickingRepository(session, user.tenant_id, warehouse)).delete(
        name, user.id
    )
    return response_to(f"/supervisor/{warehouse}/rules")


@router.post("/profile")
async def profile(
    request: Request,
    auth: Auth,
    session: Database,
    warehouse: UUID,
    csrf: Annotated[str, Form(max_length=64)],
    sku: Annotated[str, Form(min_length=1, max_length=64)],
    weight: Annotated[int | None, Form(ge=1, le=100_000_000)] = None,
    cube: Annotated[int | None, Form(ge=1, le=1_000_000_000)] = None,
    fragile: Annotated[bool, Form()] = False,
    hazmat: Annotated[bool, Form()] = False,
) -> Response:
    verified_request(request, csrf)
    user = await admin(request, auth)
    await RuleAdmin(PickingRepository(session, user.tenant_id, warehouse)).profile(
        sku,
        ItemProfile(weight_g=weight, cube_cm3=cube, fragile=fragile, hazmat=hazmat),
        user.id,
    )
    return response_to(f"/supervisor/{warehouse}/rules")
