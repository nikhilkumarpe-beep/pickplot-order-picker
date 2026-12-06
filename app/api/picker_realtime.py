import asyncio
import os
from collections.abc import Awaitable, Callable
from time import monotonic

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.picker_web import picker
from app.repositories.accounts import WorkerRepository
from app.schemas.auth import Identity
from app.services.auth import AuthService
from app.services.errors import Unauthorized
from app.services.picker_events import channel

router = APIRouter(prefix="/picker", include_in_schema=False)


async def identity(socket: WebSocket) -> Identity:
    sessions: async_sessionmaker[AsyncSession] = socket.app.state.sessions
    async with sessions() as session:
        return await picker(
            socket,
            AuthService(WorkerRepository(session), str(socket.app.state.jwt_secret)),
        )


@router.websocket("/events")
async def events(socket: WebSocket) -> None:
    def private_topic(user: Identity) -> str:
        return channel(user.tenant_id, user.id)

    await stream_changes(socket, identity, private_topic)


async def stream_changes(
    socket: WebSocket,
    authenticate: Callable[[WebSocket], Awaitable[Identity]],
    topic: Callable[[Identity], str],
) -> None:
    scheme = "https" if socket.url.scheme == "wss" else "http"
    origin = os.getenv("PICKPLOT_ORIGIN") or f"{scheme}://{socket.url.netloc}"
    if socket.headers.get("origin") != origin.rstrip("/"):
        await socket.close(code=1008)
        return
    try:
        worker = await authenticate(socket)
    except Unauthorized:
        await socket.close(code=1008)
        return
    redis: Redis = socket.app.state.redis
    try:
        async with redis.pubsub() as subscriber:
            await subscriber.subscribe(topic(worker))
            await subscriber.get_message(timeout=1.0)
            await socket.accept()
            await socket.send_json({"type": "ready"})
            recheck = monotonic() + 15
            while True:
                try:
                    message = await asyncio.wait_for(socket.receive(), timeout=0.2)
                    if message["type"] == "websocket.disconnect":
                        return
                except TimeoutError:
                    pass
                change = await subscriber.get_message(
                    ignore_subscribe_messages=True, timeout=0.8
                )
                if monotonic() >= recheck or change is not None:
                    await authenticate(socket)
                    recheck = monotonic() + 15
                if change and change["data"] == b"picking.changed":
                    await socket.send_json({"type": "picking.changed"})
    except WebSocketDisconnect:
        return
    except Unauthorized:
        await socket.close(code=1008)
    except (RedisError, OSError):
        await socket.close(code=1013)
