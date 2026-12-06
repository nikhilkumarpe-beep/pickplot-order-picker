import hmac
import os
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, Request, WebSocket
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.dependencies import Auth, Database
from app.api.picker_realtime import stream_changes
from app.api.picker_web import enforce_origin, render, token_for
from app.models import Role
from app.repositories.accounts import WorkerRepository
from app.repositories.layout import LayoutRepository
from app.repositories.picking import PickingRepository
from app.repositories.supervisor import SupervisorRepository
from app.schemas.auth import Identity, Login
from app.services.auth import AuthService
from app.services.errors import Unauthorized
from app.services.picker_events import publish_warehouse, warehouse_channel
from app.services.supervisor import SupervisorService

router = APIRouter(prefix="/supervisor", include_in_schema=False)
COOKIE = "pickplot_supervisor"


async def manager(request: Request | WebSocket, auth: AuthService) -> Identity:
    user = await auth.authenticate(request.cookies.get(COOKIE, ""))
    if user.role not in (Role.ADMIN, Role.SUPERVISOR):
        raise Unauthorized("Supervisor or Admin role required.")
    return user


def verified_request(request: Request, csrf: str) -> None:
    enforce_origin(request)
    if not hmac.compare_digest(
        token_for(request.cookies.get(COOKIE, "")).encode(), csrf.encode()
    ):
        raise HTTPException(403, "Reload the dashboard before submitting.")


def response_to(location: str) -> RedirectResponse:
    return RedirectResponse(location, 303, headers={"Cache-Control": "no-store"})


@router.get("")
async def home(request: Request, auth: Auth, session: Database) -> Response:
    try:
        user = await manager(request, auth)
    except Unauthorized:
        return render(request, "supervisor/login.html")
    warehouses = await LayoutRepository(session, user.tenant_id).warehouses()
    if not warehouses:
        return render(request, "supervisor/home.html", warehouses=[], user=user)
    return response_to(f"/supervisor/{warehouses[0].id}")


@router.post("/login")
async def login(
    request: Request,
    auth: Auth,
    tenant: Annotated[str, Form(max_length=64)],
    email: Annotated[str, Form(max_length=254)],
    password: Annotated[str, Form(max_length=256)],
) -> Response:
    enforce_origin(request)
    try:
        jwt = await auth.login(
            Login.model_validate(
                {"tenant": tenant, "email": email, "password": password}
            )
        )
        if (await auth.authenticate(jwt)).role not in (Role.ADMIN, Role.SUPERVISOR):
            raise Unauthorized("Supervisor or Admin role required.")
    except (Unauthorized, ValidationError):
        return render(
            request,
            "supervisor/login.html",
            message="Check your supervisor credentials.",
        )
    response = response_to("/supervisor")
    response.set_cookie(
        COOKIE,
        jwt,
        max_age=900,
        httponly=True,
        samesite="strict",
        path="/supervisor",
        secure=request.url.scheme == "https"
        or os.getenv("PICKPLOT_ORIGIN", "").startswith("https://"),
    )
    return response


@router.post("/logout")
async def logout(
    request: Request, csrf: Annotated[str, Form(max_length=64)]
) -> Response:
    verified_request(request, csrf)
    response = response_to("/supervisor")
    response.delete_cookie(COOKIE, path="/supervisor")
    return response


def service(
    session: AsyncSession, user: Identity, warehouse: UUID
) -> SupervisorService:
    return SupervisorService(
        SupervisorRepository(session, user.tenant_id, warehouse),
        PickingRepository(session, user.tenant_id, warehouse),
    )


@router.get("/{warehouse}")
async def dashboard(
    request: Request, auth: Auth, session: Database, warehouse: UUID
) -> Response:
    try:
        user = await manager(request, auth)
    except Unauthorized:
        if request.headers.get("HX-Request") == "true":
            raise
        return response_to("/supervisor")
    return await dashboard_response(request, session, user, warehouse)


async def dashboard_response(
    request: Request,
    session: AsyncSession,
    user: Identity,
    warehouse: UUID,
    message: str = "",
) -> Response:
    data = await service(session, user, warehouse).snapshot()
    fragment = request.headers.get("HX-Request") == "true"
    return render(
        request,
        "supervisor/panel.html" if fragment else "supervisor/home.html",
        data=data,
        warehouses=[]
        if fragment
        else await LayoutRepository(session, user.tenant_id).warehouses(),
        user=user,
        csrf=token_for(request.cookies.get(COOKIE, "")),
        message=message,
    )


@router.post("/{warehouse}/waves")
async def release(
    request: Request,
    auth: Auth,
    session: Database,
    warehouse: UUID,
    background: BackgroundTasks,
    csrf: Annotated[str, Form(max_length=64)],
    name: Annotated[str, Form(min_length=1, max_length=80)],
    groups: Annotated[list[UUID], Form(min_length=1, max_length=50)],
) -> Response:
    verified_request(request, csrf)
    user = await manager(request, auth)
    if not name.strip() or len(set(groups)) != len(groups):
        raise HTTPException(422, "Provide a wave name and distinct groups.")
    await service(session, user, warehouse).release(name.strip(), groups, user.id)
    return changed(request, background, user, warehouse, "Wave released.")


@router.post("/{warehouse}/orders/{order}/priority")
async def priority(
    request: Request,
    auth: Auth,
    session: Database,
    warehouse: UUID,
    order: UUID,
    background: BackgroundTasks,
    csrf: Annotated[str, Form(max_length=64)],
    value: Annotated[int, Form(ge=0, le=100)],
    reason: Annotated[str, Form(min_length=1, max_length=240)],
) -> Response:
    verified_request(request, csrf)
    user = await manager(request, auth)
    if not reason.strip():
        raise HTTPException(422, "Enter a reason for the override.")
    await service(session, user, warehouse).prioritize(
        order, value, reason.strip(), user.id
    )
    return changed(request, background, user, warehouse, "Priority updated.")


@router.post("/{warehouse}/exceptions/{outcome}")
async def acknowledge(
    request: Request,
    auth: Auth,
    session: Database,
    warehouse: UUID,
    outcome: UUID,
    background: BackgroundTasks,
    csrf: Annotated[str, Form(max_length=64)],
) -> Response:
    verified_request(request, csrf)
    user = await manager(request, auth)
    await service(session, user, warehouse).acknowledge(outcome, user.id)
    return changed(request, background, user, warehouse, "Exception acknowledged.")


def changed(
    request: Request,
    background: BackgroundTasks,
    user: Identity,
    warehouse: UUID,
    message: Literal["Wave released.", "Priority updated.", "Exception acknowledged."],
) -> Response:
    background.add_task(
        publish_warehouse, request.app.state.redis, user.tenant_id, warehouse
    )
    if request.headers.get("HX-Request") == "true":
        return Response(
            status_code=204,
            headers={
                "HX-Trigger": "supervisor-change",
                "X-PickPlot-Message": message,
                "Cache-Control": "no-store",
            },
        )
    return response_to(f"/supervisor/{warehouse}")


@router.websocket("/{warehouse}/events")
async def events(socket: WebSocket, warehouse: UUID) -> None:
    async def authenticate(connection: WebSocket) -> Identity:
        sessions: async_sessionmaker[AsyncSession] = connection.app.state.sessions
        async with sessions() as session:
            user = await manager(
                connection,
                AuthService(
                    WorkerRepository(session), str(connection.app.state.jwt_secret)
                ),
            )
            if (
                await PickingRepository(session, user.tenant_id, warehouse).warehouse()
                is None
            ):
                raise Unauthorized("Warehouse unavailable.")
            return user

    def topic(user: Identity) -> str:
        return warehouse_channel(user.tenant_id, warehouse)

    await stream_changes(socket, authenticate, topic)
