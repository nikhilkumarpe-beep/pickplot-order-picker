import json
import logging
import os
from dataclasses import dataclass
from datetime import UTC
from typing import ClassVar
from uuid import UUID

from arq import cron
from arq.connections import RedisSettings
from arq.cron import CronJob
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
from app.services.inventory_control import InventoryService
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


class WorkerSettings:
    redis_settings = redis_settings()
    job_serializer = staticmethod(serialize)
    job_deserializer = staticmethod(deserialize)
    on_startup = startup
    on_shutdown = shutdown
    timezone = UTC
    cron_jobs: ClassVar[list[CronJob]] = [
        cron(nightly_slotting, hour=2, minute=0),
        cron(min_max_replenishment, minute={0, 15, 30, 45}, second=20),
    ]
