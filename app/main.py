import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from inspect import isawaitable
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.api.inventory_control import router as inventory_router
from app.api.picker_realtime import router as picker_realtime_router
from app.api.picker_web import router as picker_web_router
from app.api.picking import router as picking_router
from app.api.routes import router
from app.api.routing import router as routing_router
from app.api.rules import router as rules_router
from app.api.simulation import api as simulation_api
from app.api.simulation import web as simulation_web
from app.api.supervisor import router as supervisor_router
from app.db import database_url
from app.models import Tenant
from app.observability import OperationsMiddleware, configure_logging
from app.observability import router as metrics_router
from app.services.errors import (
    Conflict,
    InvalidConfiguration,
    MissingResource,
    Unauthorized,
)

templates = Jinja2Templates(directory=Path(__file__).with_name("templates"))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    secret = os.getenv("JWT_SECRET", "")
    if len(secret.encode()) < 32:
        raise RuntimeError("JWT_SECRET must be at least 32 bytes.")
    configure_logging()
    database = database_url()
    app.state.rate_namespace = (
        os.getenv("PICKPLOT_RATE_NAMESPACE") or database.database or "default"
    )
    engine = create_async_engine(
        database, pool_pre_ping=True, connect_args={"timeout": 4}
    )
    app.state.engine = engine
    app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
    app.state.jwt_secret = secret
    redis = Redis.from_url(
        os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        socket_timeout=0.25,
        socket_connect_timeout=0.25,
        retry=Retry(NoBackoff(), 0),
    )
    app.state.redis = redis
    try:
        yield
    finally:
        await redis.aclose()
        await engine.dispose()


def error_response(
    status: int,
) -> Callable[[Request, Exception], Awaitable[JSONResponse]]:
    async def handle(request: Request, error: Exception) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
        return JSONResponse({"detail": str(error)}, status_code=status, headers=headers)

    return handle


app = FastAPI(title="PickPlot WMS", lifespan=lifespan)
app.add_middleware(OperationsMiddleware)
app.include_router(metrics_router)
app.include_router(router)
app.include_router(picking_router)
app.include_router(picker_web_router)
app.include_router(picker_realtime_router)
app.include_router(routing_router)
app.include_router(supervisor_router)
app.include_router(rules_router)
app.include_router(inventory_router)
app.include_router(simulation_api)
app.include_router(simulation_web)
app.mount(
    "/static", StaticFiles(directory=Path(__file__).with_name("static")), name="static"
)
for exception, status in [
    (Unauthorized, 401),
    (MissingResource, 404),
    (InvalidConfiguration, 422),
    (Conflict, 409),
]:
    app.add_exception_handler(exception, error_response(status))


@app.get("/", include_in_schema=False)
async def home(request: Request) -> Response:
    return templates.TemplateResponse(request, "index.html")


@app.get("/layout-editor", include_in_schema=False)
async def editor(request: Request) -> Response:
    return templates.TemplateResponse(request, "layout.html")


@app.get("/health/ready", include_in_schema=False)
async def ready(request: Request) -> JSONResponse:
    try:
        engine: AsyncEngine = request.app.state.engine
        async with engine.connect() as connection:
            await connection.execute(select(Tenant.id).limit(1))
        redis: Redis = request.app.state.redis
        ping = redis.ping()
        if not (await ping if isawaitable(ping) else ping):
            raise RedisError("PING failed")
    except (SQLAlchemyError, OSError, RedisError):
        return JSONResponse({"status": "unavailable"}, 503)
    return JSONResponse({"status": "ready"})
