from dataclasses import dataclass
from uuid import UUID

from starlette.concurrency import run_in_threadpool

from app.models import Role, Warehouse
from app.repositories.layout import LayoutRepository
from app.repositories.route_cache import DistanceCache, cache_key
from app.repositories.routing import RouteRepository
from app.schemas.auth import Identity
from app.schemas.graph import GraphLayout
from app.schemas.routing import (
    DistanceMatrix,
    MatrixStatus,
    RouteRequest,
    RouteResult,
    RoutingOptions,
)
from app.services.errors import InvalidConfiguration, MissingResource
from app.services.route_solver import ordered_route, route
from app.services.routing_graph import RoutingGraph, compile_layout, precompute


@dataclass(frozen=True)
class PreparedLayout:
    layout: RoutingGraph
    matrix: DistanceMatrix
    revision: int


def prepare_graph(row: Warehouse) -> RoutingGraph:
    return compile_layout(GraphLayout.model_validate(row.layout_graph))


class RoutingService:
    def __init__(
        self, layouts: LayoutRepository, routes: RouteRepository, cache: DistanceCache
    ) -> None:
        self.layouts = layouts
        self.routes = routes
        self.cache = cache

    async def _prepare(self, warehouse_id: UUID) -> PreparedLayout:
        row = await self.layouts.warehouse(warehouse_id)
        if row is None:
            raise MissingResource("Warehouse not found.")
        if row.layout_graph is None:
            raise InvalidConfiguration(
                "Save a warehouse layout before planning routes."
            )
        key = cache_key(row.tenant_id, row.id, row.layout_revision)
        compiled = await run_in_threadpool(prepare_graph, row)
        matrix = await self.cache.get(key)
        if matrix is None:
            matrix = await run_in_threadpool(precompute, compiled)
            await self.cache.put(key, matrix)
        return PreparedLayout(compiled, matrix, row.layout_revision)

    async def prewarm(self, warehouse_id: UUID) -> MatrixStatus:
        prepared = await self._prepare(warehouse_id)
        return MatrixStatus(
            layout_revision=prepared.revision, terminals=len(prepared.matrix.rows)
        )

    async def plan(self, warehouse_id: UUID, request: RouteRequest) -> RouteResult:
        prepared = await self._prepare(warehouse_id)
        return await run_in_threadpool(
            route, prepared.layout, prepared.matrix, prepared.revision, request
        )

    async def ordered(self, warehouse_id: UUID, locations: list[str]) -> RouteResult:
        prepared = await self._prepare(warehouse_id)
        return await run_in_threadpool(
            ordered_route,
            prepared.layout,
            prepared.matrix,
            prepared.revision,
            locations,
        )

    async def for_group(
        self,
        warehouse_id: UUID,
        group_id: UUID,
        options: RoutingOptions,
        user: Identity,
    ) -> RouteResult:
        locations = await self.routes.group_locations(
            warehouse_id, group_id, user.id if user.role == Role.PICKER else None
        )
        if not locations:
            raise MissingResource(
                "Pick group not found or no remaining pick locations."
            )
        if len(locations) > 200:
            raise InvalidConfiguration(
                "A route can contain at most 200 distinct pick locations."
            )
        request = RouteRequest(
            locations=locations,
            algorithm=options.algorithm,
            aisle_axis=options.aisle_axis,
            return_to_entry=options.return_to_entry,
        )
        return await self.plan(warehouse_id, request)
