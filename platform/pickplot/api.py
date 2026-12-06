import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from inspect import isawaitable
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from pickplot.db import WarehouseRow, engine, session
from pickplot.domain import RouteRequest, Warehouse
from pickplot.repository import (
    TenantRepository,
    WarehouseRecord,
    WarehouseRepository,
    WarehouseSummary,
)
from pickplot.service import (
    InvalidRoute,
    Revision,
    RoutePreview,
    StaleRevision,
    TenantService,
    UnknownTenant,
    UnknownWarehouse,
    WarehouseService,
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    await engine.dispose()


app = FastAPI(title="PickPlot", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)
Database = Annotated[AsyncSession, Depends(session, scope="function")]


async def tenant(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    database: Database,
) -> UUID:
    return await TenantService(TenantRepository(database)).authenticate(
        credentials.credentials if credentials else ""
    )


def service(
    tenant_id: Annotated[UUID, Depends(tenant)], database: Database
) -> WarehouseService:
    return WarehouseService(WarehouseRepository(database, tenant_id))


Service = Annotated[WarehouseService, Depends(service)]


@app.exception_handler(UnknownTenant)
async def unauthorized(request: Request, error: Exception) -> JSONResponse:
    return JSONResponse(
        {"detail": str(error)}, 401, headers={"WWW-Authenticate": "Bearer"}
    )


@app.exception_handler(UnknownWarehouse)
async def missing(request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 404)


@app.exception_handler(StaleRevision)
async def conflict(request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 409)


@app.exception_handler(InvalidRoute)
async def invalid_route(request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 422)


@app.exception_handler(OperationalError)
async def database_unavailable(request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": "Database unavailable."}, 503)


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(
        Path(__file__).with_name("index.html"), headers={"Cache-Control": "no-store"}
    )


@app.get("/health/ready", include_in_schema=False)
async def ready() -> dict[str, str]:
    try:
        async with engine.connect() as connection:
            await connection.execute(select(WarehouseRow.id).limit(1))
        async with Redis.from_url(
            os.getenv("REDIS_URL", "redis://localhost:6379/0"),
            socket_timeout=3,
            socket_connect_timeout=3,
        ) as client:
            result = client.ping()
            if not (await result if isawaitable(result) else result):
                raise RedisError("PING failed")
    except (DBAPIError, OSError, RedisError):
        raise HTTPException(503, "Storage unavailable.") from None
    return {"status": "ready"}


@app.get("/warehouses")
async def warehouses(use_case: Service) -> list[WarehouseSummary]:
    return await use_case.list()


@app.post("/warehouses", status_code=201)
async def create(config: Warehouse, use_case: Service) -> WarehouseRecord:
    return await use_case.create(config)


@app.get("/warehouses/{warehouse_id}")
async def read(warehouse_id: UUID, use_case: Service) -> WarehouseRecord:
    return await use_case.read(warehouse_id)


@app.put("/warehouses/{warehouse_id}")
async def update(
    warehouse_id: UUID, payload: Revision, use_case: Service
) -> WarehouseRecord:
    return await use_case.update(warehouse_id, payload)


@app.post("/warehouses/{warehouse_id}/routes")
async def route(
    warehouse_id: UUID, payload: RouteRequest, use_case: Service
) -> RoutePreview:
    return await use_case.route(warehouse_id, payload)
