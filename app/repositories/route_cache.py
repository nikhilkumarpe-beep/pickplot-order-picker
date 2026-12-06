import zlib
from uuid import UUID

from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from starlette.concurrency import run_in_threadpool

from app.schemas.routing import DistanceMatrix


def cache_key(tenant_id: UUID, warehouse_id: UUID, revision: int) -> str:
    return f"pickplot:directed-distances:v1:{tenant_id}:{warehouse_id}:{revision}"


def encode(matrix: DistanceMatrix) -> bytes:
    return zlib.compress(matrix.model_dump_json().encode(), level=1)


def decode(raw: bytes) -> DistanceMatrix:
    return DistanceMatrix.model_validate_json(zlib.decompress(raw))


class DistanceCache:
    def __init__(self, client: Redis) -> None:
        self.client = client

    async def get(self, key: str) -> DistanceMatrix | None:
        try:
            raw: object = await self.client.get(key)
            return (
                await run_in_threadpool(decode, raw) if isinstance(raw, bytes) else None
            )
        except (RedisError, OSError, ValidationError, zlib.error):
            return None

    async def put(self, key: str, matrix: DistanceMatrix) -> None:
        try:
            raw = await run_in_threadpool(encode, matrix)
            await self.client.set(key, raw, ex=3600)
        except (RedisError, OSError):
            # The saved warehouse graph is authoritative even during a cache outage.
            return
