import json
import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import ClassVar
from uuid import UUID

from arq import cron
from arq.connections import ArqRedis, RedisSettings
from arq.cron import CronJob
from arq.typing import WorkerCoroutine
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.db import database_url
from app.models import Warehouse
from app.repositories.inventory_control import InventoryRepository
from app.repositories.simulation import pending_runs
from app.services.inventory_control import InventoryService
from app.services.simulation_runs import execute
from app.services.slotting import recommend

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Resources:
    engine: AsyncEngine
    sessions: async_sessionmaker[AsyncSession]


def serialize(value: object) -> bytes:
    return json.dumps(value, separators=(",", ":")).encode()


def deserialize(value: bytes) -> dict[str, object]:
    data: object = json.loads(value)
    if not isinstance(data, dict):
        raise TypeError("Job payload must be an object.")
    return data


def redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0"))


async def startup(ctx: dict[str, object]) -> None:
    engine = create_async_engine(database_url(), pool_pre_ping=True)
    ctx["resources"] = Resources(
        engine, async_sessionmaker(engine, expire_on_commit=False)
    )


async def shutdown(ctx: dict[str, object]) -> None:
    await resources(ctx).engine.dispose()


def resources(ctx: dict[str, object]) -> Resources:
    runtime = ctx["resources"]
    if not isinstance(runtime, Resources):
        raise TypeError("Job resources are unavailable.")
    return runtime


async def warehouse_ids(
    sessions: async_sessionmaker[AsyncSession],
) -> list[tuple[UUID, UUID]]:
    async with sessions() as session:
        rows = await session.execute(select(Warehouse.tenant_id, Warehouse.id))
        return [(tenant, warehouse) for tenant, warehouse in rows.tuples()]


async def nightly_slotting(ctx: dict[str, object]) -> None:
    sessions = resources(ctx).sessions
    for tenant, warehouse in await warehouse_ids(sessions):
        try:
            async with sessions.begin() as session:
                await recommend(session, tenant, warehouse)
        except Exception:
            LOGGER.exception("Slotting failed for warehouse %s", warehouse)


async def min_max_replenishment(ctx: dict[str, object]) -> None:
    sessions = resources(ctx).sessions
    for tenant, warehouse in await warehouse_ids(sessions):
        try:
            async with sessions.begin() as session:
                await InventoryService(
                    InventoryRepository(session, tenant, warehouse)
                ).plan()
        except Exception:
            LOGGER.exception(
                "Replenishment planning failed for warehouse %s", warehouse
            )


async def enqueue_simulation(identifier: UUID) -> None:
    queue = ArqRedis.from_url(
        os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0"),
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
    )
    queue.job_serializer = serialize
    queue.job_deserializer = deserialize
    try:
        await queue.enqueue_job(
            "simulate", str(identifier), _job_id=f"simulation:{identifier}"
        )
    except (RedisError, OSError):
        LOGGER.warning("Simulation %s is waiting for a Redis connection.", identifier)
    finally:
        await queue.aclose()


async def dispatch_simulations(ctx: dict[str, object]) -> None:
    async with resources(ctx).sessions() as session:
        jobs = await pending_runs(session, datetime.now(UTC))
    for identifier in jobs:
        await enqueue_simulation(identifier)


async def simulate(ctx: dict[str, object], identifier: str) -> None:
    await execute(resources(ctx).sessions, UUID(identifier))


class WorkerSettings:
    redis_settings = redis_settings()
    job_serializer = staticmethod(serialize)
    job_deserializer = staticmethod(deserialize)
    on_startup = startup
    on_shutdown = shutdown
    timezone = UTC
    functions: ClassVar[list[WorkerCoroutine]] = [simulate]
    keep_result = 0
    max_jobs = 3
    job_timeout = 120
    cron_jobs: ClassVar[list[CronJob]] = [
        cron(dispatch_simulations, second={5, 20, 35, 50}),
        cron(nightly_slotting, hour=2, minute=0),
        cron(min_max_replenishment, minute={0, 15, 30, 45}, second=20),
    ]
