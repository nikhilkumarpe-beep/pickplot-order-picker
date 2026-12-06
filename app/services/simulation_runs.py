import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.concurrency import run_in_threadpool

from app.models import SimulationRun
from app.repositories.picking import PickingRepository
from app.repositories.simulation import SimulationRepository, lock_run
from app.schemas.graph import GraphLayout
from app.schemas.simulation import (
    ReplayOrder,
    SimulationMetrics,
    SimulationRequest,
    SimulationView,
)
from app.services.errors import InvalidConfiguration, MissingResource
from app.services.picking import PickingService
from app.services.simulator import run_comparison

LOGGER = logging.getLogger(__name__)
ORDERS = TypeAdapter(list[ReplayOrder])
METRICS = TypeAdapter(list[SimulationMetrics])


class Simulations:
    def __init__(self, session: AsyncSession, tenant: UUID, warehouse: UUID) -> None:
        self.repo = SimulationRepository(session, tenant, warehouse)
        self.picking = PickingService(PickingRepository(session, tenant, warehouse))

    async def submit(self, request: SimulationRequest, user: UUID) -> SimulationRun:
        site = await self.picking.warehouse()
        if site.layout_graph is None:
            raise InvalidConfiguration(
                "Publish a warehouse layout to run a comparison."
            )
        graph = GraphLayout.model_validate(site.layout_graph)
        orders = await self.repo.demand(request.day)
        mapped = {node.location_code for node in graph.nodes if node.location_code}
        unknown = {stop.location for order in orders for stop in order.stops} - mapped
        if unknown:
            raise InvalidConfiguration(
                f"Map the replay's allocated locations, including {min(unknown)}."
            )
        row = SimulationRun(
            id=uuid4(),
            tenant_id=site.tenant_id,
            warehouse_id=site.id,
            requested_by=user,
            layout_revision=site.layout_revision,
            request=request.model_dump(mode="json"),
            inputs={
                "layout": graph.model_dump(mode="json"),
                "orders": ORDERS.dump_python(orders, mode="json"),
            },
        )
        self.repo.session.add(row)
        await self.repo.session.flush()
        return row

    async def get(self, identifier: UUID) -> SimulationRun:
        row = await self.repo.get(identifier)
        if row is None:
            raise MissingResource("Simulation run not found.")
        return row

    @staticmethod
    def view(run: SimulationRun) -> SimulationView:
        return SimulationView(
            id=run.id,
            layout_revision=run.layout_revision,
            status=run.status,
            created_at=run.created_at,
            request=SimulationRequest.model_validate(run.request),
            error=run.error,
            results=METRICS.validate_python(run.results)
            if run.results is not None
            else None,
        )


async def execute(sessions: async_sessionmaker[AsyncSession], identifier: UUID) -> None:
    now = datetime.now(UTC)
    attempt = uuid4()
    async with sessions.begin() as session:
        row = await lock_run(session, identifier)
        if (
            row is None
            or row.status in ("completed", "failed")
            or (
                row.status == "running"
                and row.lease_until is not None
                and row.lease_until > now
            )
        ):
            return
        row.status, row.lease_until, row.attempt = (
            "running",
            now + timedelta(minutes=5),
            attempt,
        )
        raw_input, raw_request, revision = row.inputs, row.request, row.layout_revision

    error = None
    results = None
    try:
        request = SimulationRequest.model_validate(raw_request)
        graph = GraphLayout.model_validate(raw_input["layout"])
        orders = ORDERS.validate_python(raw_input["orders"])
        result = await run_in_threadpool(
            run_comparison, graph, revision, orders, request
        )
        results = [scenario.model_dump(mode="json") for scenario in result]
    except InvalidConfiguration as problem:
        error = str(problem)[:240]
    except Exception:
        LOGGER.exception("Simulation %s failed.", identifier)
        error = "The simulator encountered an unexpected error."
    async with sessions.begin() as session:
        row = await lock_run(session, identifier)
        if row is not None and row.attempt == attempt:
            row.results, row.error = results, error
            row.status = "failed" if error else "completed"
            row.lease_until = None
