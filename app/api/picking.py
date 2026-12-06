from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Header,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import Current, Database, Manager
from app.models import Role
from app.repositories.picking import PickingRepository
from app.schemas.auth import Identity
from app.schemas.execution import SubstitutionPolicy
from app.schemas.picking import (
    Claim,
    IncomingOrders,
    IngestionResult,
    PickingConfiguration,
)
from app.services.execution import configure_substitutions
from app.services.order_import import MAX_UPLOAD, parse_orders_csv
from app.services.picker_events import publish_change, publish_warehouse
from app.services.picking import PickingService

router = APIRouter(prefix="/api/v1/warehouses/{warehouse_id}", tags=["picking"])
Key = Annotated[
    str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9._:-]{1,128}$")
]


def picking(warehouse_id: UUID, user: Current, session: Database) -> PickingService:
    return PickingService(PickingRepository(session, user.tenant_id, warehouse_id))


def picker(user: Current) -> Identity:
    if user.role != Role.PICKER:
        raise HTTPException(403, "Picker role required.")
    return user


Picking = Annotated[PickingService, Depends(picking)]
Picker = Annotated[Identity, Depends(picker)]


@router.put("/picking-configuration")
async def configure(
    data: PickingConfiguration, service: Picking, user: Manager
) -> PickingConfiguration:
    return await service.configure(data, user.id)


@router.post("/orders/webhook", status_code=201)
async def webhook(
    data: IncomingOrders,
    key: Key,
    service: Picking,
    user: Manager,
    request: Request,
    background: BackgroundTasks,
) -> IngestionResult:
    result = await service.ingest(data, key, user.id)
    background.add_task(
        publish_warehouse,
        request.app.state.redis,
        user.tenant_id,
        service.repository.warehouse_id,
    )
    return result


@router.post("/orders/csv", status_code=201)
async def upload_csv(
    file: Annotated[UploadFile, File()],
    key: Key,
    service: Picking,
    user: Manager,
    request: Request,
    background: BackgroundTasks,
) -> IngestionResult:
    content = await file.read(MAX_UPLOAD + 1)
    if len(content) > MAX_UPLOAD:
        raise HTTPException(413, "CSV exceeds the 1 MB limit.")
    return await webhook(
        await run_in_threadpool(parse_orders_csv, content),
        key,
        service,
        user,
        request,
        background,
    )


@router.post(
    "/tasks/claim",
    response_model=Claim,
    responses={204: {"description": "No unclaimed task group."}},
)
async def claim(
    service: Picking, user: Picker, request: Request, background: BackgroundTasks
) -> Claim | Response:
    result = await service.claim(user.id)
    if result is None:
        return Response(status_code=204)
    background.add_task(
        publish_change, request.app.state.redis, user.tenant_id, user.id
    )
    background.add_task(
        publish_warehouse,
        request.app.state.redis,
        user.tenant_id,
        service.repository.warehouse_id,
    )
    return result


@router.put("/substitutions")
async def substitutions(
    data: SubstitutionPolicy, service: Picking, user: Manager
) -> SubstitutionPolicy:
    return await configure_substitutions(service.repository, data, user.id)
