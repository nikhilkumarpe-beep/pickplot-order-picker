import os
from hashlib import sha256
from hmac import compare_digest
from inspect import isawaitable
from time import monotonic
from uuid import uuid4

import structlog
from fastapi import APIRouter, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from redis.asyncio import Redis
from redis.exceptions import RedisError
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = structlog.get_logger("pickplot.http")
REQUESTS = Counter(
    "pickplot_http_requests", "HTTP responses", ["method", "route", "status"]
)
LATENCY = Histogram(
    "pickplot_http_duration_seconds", "HTTP response time", ["method", "route"]
)
LIMITS = Counter(
    "pickplot_rate_limit", "Rate limiter decisions", ["policy", "decision"]
)
LOGIN = {"/api/v1/auth/token", "/picker/login", "/supervisor/login"}
WINDOW = 60
TAKE = """
local used = redis.call('INCR', KEYS[1])
if used == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {used, redis.call('TTL', KEYS[1])}
"""
CSP = (
    "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; "
    "form-action 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self' https://cdn.jsdelivr.net; connect-src 'self'; "
    "worker-src 'self'; font-src 'self' https://cdn.jsdelivr.net"
)
ROUTE_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}


def configure_logging() -> None:
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.add_log_level,
            structlog.processors.JSONRenderer(),
        ],
        cache_logger_on_first_use=True,
    )


def security_headers(
    headers: MutableHeaders, path: str, tls: bool, request_id: str
) -> None:
    policy = CSP
    if path in ("/docs", "/docs/oauth2-redirect", "/redoc"):
        policy = policy.replace(
            "script-src 'self'", "script-src 'self' 'unsafe-inline'"
        ).replace(
            "img-src 'self' data:", "img-src 'self' data: https://fastapi.tiangolo.com"
        )
    if path == "/redoc":
        policy = policy.replace(
            "font-src 'self'", "font-src 'self' https://fonts.gstatic.com"
        ).replace("style-src 'self'", "style-src 'self' https://fonts.googleapis.com")
    headers["Content-Security-Policy"] = policy
    headers["X-Content-Type-Options"] = "nosniff"
    headers["X-Frame-Options"] = "DENY"
    headers["Referrer-Policy"] = "same-origin"
    headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
    headers["X-Request-ID"] = request_id
    if tls:
        headers["Strict-Transport-Security"] = "max-age=31536000"
    if (
        path.startswith(("/api/", "/picker", "/supervisor"))
        and path != "/picker/service-worker.js"
    ):
        headers["Cache-Control"] = "no-store, private"


class OperationsMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        method = scope.get("method", "WS")
        method = method if method in ROUTE_METHODS else "OTHER"
        identifier = uuid4().hex
        start = monotonic()
        status = 500
        tls = scope["scheme"] in ("https", "wss") or os.getenv(
            "PICKPLOT_ORIGIN", ""
        ).startswith("https://")

        async def headers_send(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                security_headers(MutableHeaders(scope=message), path, tls, identifier)
            await send(message)

        try:
            decision = await self.limit(scope, path, method)
            if decision is not None:
                if scope["type"] == "websocket":
                    await receive()
                    await send({"type": "websocket.close", "code": 1013})
                    return
                code, retry = decision
                response = JSONResponse(
                    {
                        "detail": "Rate limit exceeded."
                        if code == 429
                        else "Write protection is temporarily unavailable."
                    },
                    status_code=code,
                    headers={"Retry-After": str(retry)},
                )
                await response(scope, receive, headers_send)
                return
            await self.app(scope, receive, headers_send)
        finally:
            if (
                scope["type"] == "http"
                and not path.startswith("/static/")
                and path != "/metrics"
            ):
                route = getattr(scope.get("route"), "path", None) or "<unmatched>"
                elapsed = monotonic() - start
                REQUESTS.labels(method, route, str(status)).inc()
                LATENCY.labels(method, route).observe(elapsed)
                logger.info(
                    "http.request",
                    request_id=identifier,
                    method=method,
                    route=route,
                    status=status,
                    duration_ms=round(1000 * elapsed, 2),
                )

    async def limit(
        self, scope: Scope, path: str, method: str
    ) -> tuple[int, int] | None:
        if path.startswith("/static/") or path in (
            "/health/ready",
            "/metrics",
            "/picker/service-worker.js",
        ):
            return None
        closing = scope["type"] == "websocket"
        if closing:
            policy, maximum = "socket", 60
        elif method == "POST" and path in LOGIN:
            policy, maximum = "login", 15
        elif method in ("GET", "HEAD", "OPTIONS"):
            policy, maximum = "read", 1200
        else:
            policy, maximum = "write", 600
        peer = scope["client"][0] if scope.get("client") else "unknown"
        app = scope["app"]
        redis: Redis = app.state.redis
        digest = sha256(peer.encode()).hexdigest()
        namespace = app.state.rate_namespace
        try:
            reply = redis.eval(
                TAKE, 1, f"pickplot:rate:{namespace}:{policy}:{digest}", str(WINDOW)
            )
            result: object = await reply if isawaitable(reply) else reply
            if not isinstance(result, list) or len(result) != 2:
                raise RedisError("Unexpected rate counter response.")
            used, ttl = result
        except (RedisError, OSError):
            LIMITS.labels(policy, "unavailable").inc()
            return (503, 5) if policy in ("login", "write") else None
        if used > maximum:
            LIMITS.labels(policy, "blocked").inc()
            return 429, max(1, int(ttl))
        return None


router = APIRouter(include_in_schema=False)


@router.get("/metrics")
async def metrics(request: Request) -> Response:
    secret = os.getenv("PICKPLOT_METRICS_TOKEN", "")
    peer = request.client.host if request.client else ""
    allowed = compare_digest(
        request.headers.get("authorization", "").encode(), f"Bearer {secret}".encode()
    )
    if (secret and not allowed) or (not secret and peer not in ("127.0.0.1", "::1")):
        raise HTTPException(403, "Metrics access denied.")
    return Response(
        generate_latest(),
        media_type=CONTENT_TYPE_LATEST,
        headers={"Cache-Control": "no-store"},
    )
