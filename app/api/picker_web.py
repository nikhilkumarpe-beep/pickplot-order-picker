import hashlib
import hmac
import os
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from redis.asyncio import Redis
from starlette.datastructures import FormData

from app.api.dependencies import Auth, Database
from app.models import Role
from app.repositories.execution import ExecutionRepository
from app.repositories.layout import LayoutRepository
from app.repositories.picking import PickingRepository
from app.repositories.route_cache import DistanceCache
from app.repositories.routing import RouteRepository
from app.repositories.sync import SyncRepository
from app.schemas.auth import Identity, Login
from app.schemas.execution import PickSubmission, SyncEvent
from app.services.auth import AuthService
from app.services.errors import (
    Conflict,
    InvalidConfiguration,
    MissingResource,
    Unauthorized,
)
from app.services.execution import ExecutionService
from app.services.picker_events import publish_change, publish_warehouse
from app.services.routing import RoutingService
from app.services.sync import reconcile

router = APIRouter(prefix="/picker", include_in_schema=False)
templates = Jinja2Templates(directory=Path(__file__).resolve().parents[1] / "templates")
COOKIE = "pickplot_picker"


def token_for(token: str) -> str:
    return hashlib.sha256(("pickplot-form:" + token).encode()).hexdigest()


def enforce_origin(request: Request) -> None:
    expected = (
        os.getenv("PICKPLOT_ORIGIN") or f"{request.url.scheme}://{request.url.netloc}"
    )
    if request.headers.get("origin") != expected.rstrip("/"):
        raise HTTPException(403, "The form must be submitted from this site.")


def render(request: Request, name: str, **values: object) -> Response:
    response = templates.TemplateResponse(request, name, context=values)
    response.headers["Cache-Control"] = "no-store, private"
    return response


async def picker(request: Request | WebSocket, auth: AuthService) -> Identity:
    user = await auth.authenticate(request.cookies.get(COOKIE, ""))
    if user.role != Role.PICKER:
        raise Unauthorized("Sign in as a picker.")
    return user


def execution(
    request: Request, db: Database, user: Identity, warehouse: UUID
) -> ExecutionService:
    redis: Redis = request.app.state.redis
    return ExecutionService(
        ExecutionRepository(db, user.tenant_id, warehouse, user.id),
        PickingRepository(db, user.tenant_id, warehouse),
        RoutingService(
            LayoutRepository(db, user.tenant_id),
            RouteRepository(db, user.tenant_id),
            DistanceCache(redis),
        ),
    )


async def screen(
    request: Request,
    session: Database,
    user: Identity,
    warehouse: UUID | None,
    message: str = "",
    *,
    error: bool = False,
) -> Response:
    rows = await LayoutRepository(session, user.tenant_id).warehouses()
    warehouse = warehouse or (rows[0].id if rows else None)
    workspace = (
        await execution(request, session, user, warehouse).next() if warehouse else None
    )
    template = (
        "picker/work.html"
        if request.headers.get("HX-Request") == "true"
        else "picker/screen.html"
    )
    return render(
        request,
        template,
        warehouses=rows,
        workspace=workspace,
        user=user,
        csrf=token_for(request.cookies.get(COOKIE, "")),
        message=message,
        error=error,
        offline_drafts=[draft.model_dump(mode="json") for draft in workspace.drafts]
        if workspace
        else [],
    )


def value(form: FormData, name: str) -> str:
    item = form.get(name, "")
    return item if isinstance(item, str) else ""


@router.get("")
async def picker_home(
    request: Request, auth: Auth, session: Database, warehouse: UUID | None = None
) -> Response:
    try:
        user = await picker(request, auth)
    except Unauthorized:
        if request.headers.get("HX-Request") == "true":
            raise Unauthorized("Sign in again to continue.") from None
        return render(request, "picker/login.html")
    return await screen(request, session, user, warehouse)


@router.post("/login")
async def login(request: Request, auth: Auth) -> Response:
    enforce_origin(request)
    form = await request.form(max_fields=3, max_files=0, max_part_size=4096)
    try:
        credentials = Login.model_validate(
            {name: value(form, name) for name in ("tenant", "email", "password")}
        )
        token = await auth.login(credentials)
        user = await auth.authenticate(token)
        if user.role != Role.PICKER:
            raise Unauthorized("Sign in as a picker.")
    except (Unauthorized, ValidationError):
        return render(
            request,
            "picker/login.html",
            message="Sign-in failed. Check your tenant, picker email and password.",
        )
    response = RedirectResponse(
        "/picker", status_code=303, headers={"Cache-Control": "no-store"}
    )
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        max_age=900,
        samesite="strict",
        path="/picker",
        secure=request.url.scheme == "https"
        or os.getenv("PICKPLOT_ORIGIN", "").startswith("https://"),
    )
    return response


async def verified_form(
    request: Request, auth: AuthService
) -> tuple[Identity, FormData]:
    enforce_origin(request)
    user = await picker(request, auth)
    form = await request.form(max_fields=10, max_files=0, max_part_size=4096)
    if not hmac.compare_digest(
        token_for(request.cookies.get(COOKIE, "")).encode(),
        value(form, "csrf").encode(),
    ):
        raise HTTPException(403, "Reload the picker screen and resubmit.")
    return user, form


@router.post("/logout")
async def logout(request: Request, auth: Auth) -> Response:
    await verified_form(request, auth)
    response = RedirectResponse(
        "/picker", status_code=303, headers={"Cache-Control": "no-store"}
    )
    response.delete_cookie(COOKIE, path="/picker")
    return response


@router.post("/{warehouse_id}/claim")
async def claim(
    warehouse_id: UUID,
    request: Request,
    auth: Auth,
    session: Database,
    background: BackgroundTasks,
) -> Response:
    user, _ = await verified_form(request, auth)
    use_case = execution(request, session, user, warehouse_id)
    try:
        async with session.begin_nested():
            message = await use_case.claim(user.id)
    except (Conflict, InvalidConfiguration) as error:
        return await screen(
            request, session, user, warehouse_id, str(error), error=True
        )
    background.add_task(
        publish_change, request.app.state.redis, user.tenant_id, user.id
    )
    background.add_task(
        publish_warehouse, request.app.state.redis, user.tenant_id, warehouse_id
    )
    return await screen(request, session, user, warehouse_id, message)


@router.post("/{warehouse_id}/tasks/{task_id}")
async def confirm(
    warehouse_id: UUID,
    task_id: UUID,
    request: Request,
    auth: Auth,
    session: Database,
    background: BackgroundTasks,
) -> Response:
    user, form = await verified_form(request, auth)
    use_case = execution(request, session, user, warehouse_id)
    try:
        data = PickSubmission.model_validate(
            {
                key: value(form, key)
                for key in PickSubmission.model_fields
                if key not in {"lot", "counted"} or value(form, key)
            }
        )
        async with session.begin_nested():
            outcome = await use_case.confirm(task_id, data)
    except ValidationError:
        return await screen(
            request,
            session,
            user,
            warehouse_id,
            "Enter both scan codes and a whole-unit quantity.",
            error=True,
        )
    except (Conflict, InvalidConfiguration, MissingResource) as error:
        return await screen(
            request, session, user, warehouse_id, str(error), error=True
        )
    background.add_task(
        publish_change, request.app.state.redis, user.tenant_id, user.id
    )
    background.add_task(
        publish_warehouse, request.app.state.redis, user.tenant_id, warehouse_id
    )
    return await screen(
        request,
        session,
        user,
        warehouse_id,
        f"Recorded {outcome.mode}: {outcome.quantity} × {outcome.item}.",
    )


@router.post("/sync")
async def sync(
    event: SyncEvent,
    request: Request,
    auth: Auth,
    session: Database,
    background: BackgroundTasks,
) -> Response:
    enforce_origin(request)
    user = await picker(request, auth)
    expected = token_for(request.cookies.get(COOKIE, ""))
    if not hmac.compare_digest(
        expected.encode(), request.headers.get("X-Picker-CSRF", "").encode()
    ):
        raise HTTPException(403, "Reload the picker screen and resubmit.")
    result, fresh = await reconcile(
        SyncRepository(session, user),
        execution(request, session, user, event.warehouse_id),
        event,
    )
    if fresh and result.status == "applied":
        background.add_task(
            publish_change, request.app.state.redis, user.tenant_id, user.id
        )
        background.add_task(
            publish_warehouse,
            request.app.state.redis,
            user.tenant_id,
            event.warehouse_id,
        )
    return JSONResponse(
        result.model_dump(mode="json"), headers={"Cache-Control": "no-store, private"}
    )


@router.get("/service-worker.js")
async def service_worker() -> Response:
    return FileResponse(
        Path(__file__).resolve().parents[1] / "static" / "picker-sw.js",
        media_type="text/javascript",
        headers={"Service-Worker-Allowed": "/picker", "Cache-Control": "no-cache"},
    )
