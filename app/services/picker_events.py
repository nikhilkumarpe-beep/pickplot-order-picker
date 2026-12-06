from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError


def channel(tenant_id: UUID, worker_id: UUID) -> str:
    return f"pickplot:picker:v1:{tenant_id}:{worker_id}"


async def publish_change(redis: Redis, tenant_id: UUID, worker_id: UUID) -> None:
    try:
        await redis.publish(channel(tenant_id, worker_id), "picking.changed")
    except (RedisError, OSError):
        # Pub/sub is a refresh hint. PostgreSQL state and receipts are durable.
        return


def warehouse_channel(tenant_id: UUID, warehouse_id: UUID) -> str:
    return f"pickplot:supervisor:v1:{tenant_id}:{warehouse_id}"


async def publish_warehouse(redis: Redis, tenant_id: UUID, warehouse_id: UUID) -> None:
    try:
        await redis.publish(
            warehouse_channel(tenant_id, warehouse_id), "picking.changed"
        )
    except (RedisError, OSError):
        return
