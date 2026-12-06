from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Form, Request
from fastapi.responses import Response

from app.api.dependencies import Auth, Database, Manager
from app.api.picker_web import render, token_for
from app.api.supervisor import COOKIE, manager, response_to, verified_request
from app.jobs import enqueue_simulation
from app.schemas.picking import StrategyName
from app.schemas.simulation import Scenario, SimulationRequest, SimulationView
from app.services.simulation_runs import Simulations

api = APIRouter(
    prefix="/api/v1/warehouses/{warehouse}/simulations", tags=["simulation"]
)
web = APIRouter(prefix="/supervisor/{warehouse}/simulations", include_in_schema=False)


@api.post("", status_code=202)
async def submit_api(
    warehouse: UUID,
    data: SimulationRequest,
    user: Manager,
    session: Database,
    background: BackgroundTasks,
) -> SimulationView:
    service = Simulations(session, user.tenant_id, warehouse)
    run = await service.submit(data, user.id)
    background.add_task(enqueue_simulation, run.id)
    return service.view(run)


@api.get("/{identifier}")
async def result_api(
    warehouse: UUID, identifier: UUID, user: Manager, session: Database
) -> SimulationView:
    service = Simulations(session, user.tenant_id, warehouse)
    return service.view(await service.get(identifier))


@web.get("")
async def page(
    request: Request,
    warehouse: UUID,
    auth: Auth,
    session: Database,
    run: UUID | None = None,
) -> Response:
    user = await manager(request, auth)
    service = Simulations(session, user.tenant_id, warehouse)
    site = await service.picking.warehouse()
    return render(
        request,
        "supervisor/simulation.html",
        site=site,
        runs=await service.repo.recent(),
        today=datetime.now(UTC).date(),
        result=service.view(await service.get(run)) if run else None,
        csrf=token_for(request.cookies.get(COOKIE, "")),
    )


@web.get("/{identifier}")
async def result_web(
    request: Request,
    warehouse: UUID,
    identifier: UUID,
    auth: Auth,
    session: Database,
) -> Response:
    user = await manager(request, auth)
    service = Simulations(session, user.tenant_id, warehouse)
    return render(
        request,
        "supervisor/simulation_result.html",
        site=await service.picking.warehouse(),
        result=service.view(await service.get(identifier)),
    )


@web.post("")
async def submit_web(
    request: Request,
    warehouse: UUID,
    auth: Auth,
    session: Database,
    background: BackgroundTasks,
    csrf: Annotated[str, Form(max_length=64)],
    day: Annotated[date, Form()],
    strategy_a: Annotated[StrategyName, Form()],
    strategy_b: Annotated[StrategyName, Form()],
    pickers_a: Annotated[int, Form(ge=1, le=100)],
    pickers_b: Annotated[int, Form(ge=1, le=100)],
    meters: Annotated[float, Form(gt=0, le=100)],
) -> Response:
    verified_request(request, csrf)
    user = await manager(request, auth)
    service = Simulations(session, user.tenant_id, warehouse)
    data = SimulationRequest(
        day=day,
        meters_per_coordinate=meters,
        scenarios=[
            Scenario(label="Baseline", strategy=strategy_a, pickers=pickers_a),
            Scenario(label="Comparison", strategy=strategy_b, pickers=pickers_b),
        ],
    )
    run = await service.submit(data, user.id)
    background.add_task(enqueue_simulation, run.id)
    return response_to(f"/supervisor/{warehouse}/simulations?run={run.id}")
