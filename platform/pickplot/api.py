import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

import psycopg
import redis
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.types.json import Jsonb
from pydantic import Field

from pickplot.db import connect, digest, initialize
from pickplot.domain import Model, RouteRequest, Warehouse, plan


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize()
    yield


app = FastAPI(title="PickPlot", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)


class Revision(Model):
    revision: int = Field(ge=1)
    config: Warehouse


def tenant(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    if credentials and len(credentials.credentials) == 43:
        with connect() as connection:
            row = connection.execute(
                "SELECT id FROM tenants WHERE key_digest = %s",
                (digest(credentials.credentials),),
            ).fetchone()
        if row:
            return row["id"]
    raise HTTPException(401, "Invalid tenant key.", headers={"WWW-Authenticate": "Bearer"})


Tenant = Annotated[UUID, Depends(tenant)]


@app.exception_handler(psycopg.OperationalError)
async def database_unavailable(request: Request, error: Exception):
    return JSONResponse({"detail": "Database unavailable."}, status_code=503)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(Path(__file__).with_name("index.html"), headers={"Cache-Control": "no-store"})


@app.get("/health/ready", include_in_schema=False)
def ready():
    try:
        with connect() as connection:
            connection.execute("SELECT 1 FROM warehouses LIMIT 1")
        with redis.Redis.from_url(
            os.getenv("REDIS_URL", "redis://localhost:6379/0"), socket_timeout=3
        ) as client:
            client.ping()
    except (psycopg.Error, redis.RedisError):
        raise HTTPException(503, "Storage unavailable.") from None
    return {"status": "ready"}


@app.get("/warehouses")
def warehouses(tenant_id: Tenant):
    with connect() as connection:
        return connection.execute(
            "SELECT id, revision, config->>'name' AS name FROM warehouses "
            "WHERE tenant_id = %s ORDER BY name, id",
            (tenant_id,),
        ).fetchall()


@app.post("/warehouses", status_code=201)
def create(config: Warehouse, tenant_id: Tenant):
    warehouse_id = uuid4()
    with connect() as connection:
        connection.execute(
            "INSERT INTO warehouses (tenant_id, id, revision, config) VALUES (%s, %s, 1, %s)",
            (tenant_id, warehouse_id, Jsonb(config.model_dump())),
        )
    return {"id": warehouse_id, "revision": 1, "config": config}


@app.get("/warehouses/{warehouse_id}")
def read(warehouse_id: UUID, tenant_id: Tenant):
    with connect() as connection:
        row = connection.execute(
            "SELECT id, revision, config FROM warehouses WHERE tenant_id = %s AND id = %s",
            (tenant_id, warehouse_id),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Warehouse not found.")
    return row


@app.put("/warehouses/{warehouse_id}")
def update(warehouse_id: UUID, payload: Revision, tenant_id: Tenant):
    with connect() as connection:
        row = connection.execute(
            "UPDATE warehouses SET revision = revision + 1, config = %s "
            "WHERE tenant_id = %s AND id = %s AND revision = %s RETURNING id, revision, config",
            (Jsonb(payload.config.model_dump()), tenant_id, warehouse_id, payload.revision),
        ).fetchone()
        if row:
            return row
        if connection.execute(
            "SELECT 1 FROM warehouses WHERE tenant_id = %s AND id = %s",
            (tenant_id, warehouse_id),
        ).fetchone():
            raise HTTPException(409, "The configuration changed. Reload before saving.")
    raise HTTPException(404, "Warehouse not found.")


@app.post("/warehouses/{warehouse_id}/routes")
def route(warehouse_id: UUID, payload: RouteRequest, tenant_id: Tenant):
    row = read(warehouse_id, tenant_id)
    try:
        result = plan(Warehouse.model_validate(row["config"]), payload)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    return {"revision": row["revision"], **result}
