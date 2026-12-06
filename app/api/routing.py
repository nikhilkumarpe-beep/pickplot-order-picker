from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from redis.asyncio import Redis

from app.api.dependencies import Current, Database, Manager
from app.repositories.layout import LayoutRepository
from app.repositories.route_cache import DistanceCache
from app.repositories.routing import RouteRepository
from app.schemas.routing import MatrixStatus, RouteRequest, RouteResult, RoutingOptions
from app.services.routing import RoutingService

router = APIRouter(prefix="/api/v1/warehouses/{warehouse_id}", tags=["routing"])


def service(request: Request, user: Current, db: Database) -> RoutingService:
    redis: Redis = request.app.state.redis
    return RoutingService(
        LayoutRepository(db, user.tenant_id),
        RouteRepository(db, user.tenant_id),
        DistanceCache(redis),
    )


Routing = Annotated[RoutingService, Depends(service)]


@router.post("/routing/matrix")
async def prewarm(warehouse_id: UUID, use_case: Routing, user: Manager) -> MatrixStatus:
    return await use_case.prewarm(warehouse_id)


@router.post("/routing/plan")
async def plan(
    warehouse_id: UUID, data: RouteRequest, use_case: Routing, user: Manager
) -> RouteResult:
    return await use_case.plan(warehouse_id, data)


@router.post("/pick-groups/{group_id}/route")
async def group_route(
    warehouse_id: UUID,
    group_id: UUID,
    data: RoutingOptions,
    use_case: Routing,
    user: Current,
) -> RouteResult:
    return await use_case.for_group(warehouse_id, group_id, data, user)
