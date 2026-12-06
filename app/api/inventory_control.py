from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app.api.dependencies import Database, Manager
from app.repositories.inventory_control import InventoryRepository
from app.schemas.inventory_control import (
    Adjustment,
    AdjustmentView,
    CountView,
    Policies,
    ReplenishmentView,
    StockState,
)
from app.services.inventory_control import InventoryService, saved_policies

router = APIRouter(
    prefix="/api/v1/warehouses/{warehouse_id}/inventory", tags=["inventory control"]
)


def inventory(warehouse_id: UUID, user: Manager, session: Database) -> InventoryService:
    return InventoryService(InventoryRepository(session, user.tenant_id, warehouse_id))


Stock = Annotated[InventoryService, Depends(inventory)]


@router.get("")
async def balances(service: Stock) -> list[StockState]:
    await service.picking.warehouse()
    return [
        service.state(row, location, sku)
        for row, location, sku in await service.repo.stock()
    ]


@router.post("/adjustments", status_code=201)
async def adjust(data: Adjustment, service: Stock, user: Manager) -> StockState:
    return await service.adjust(data, user.id)


@router.get("/adjustments")
async def adjustment_log(service: Stock) -> list[AdjustmentView]:
    await service.picking.warehouse()
    return [
        AdjustmentView(
            id=row.id,
            worker_id=row.worker_id,
            occurred_at=row.occurred_at,
            details=row.details,
        )
        for row in await service.repo.adjustment_log()
    ]


@router.get("/min-max")
async def min_max(service: Stock) -> Policies:
    return saved_policies(await service.picking.warehouse())


@router.put("/min-max")
async def set_min_max(data: Policies, service: Stock, user: Manager) -> Policies:
    return await service.store_policies(data, user.id)


@router.post("/replenishment/plan")
async def plan(service: Stock) -> dict[str, int]:
    return {"created": await service.plan()}


@router.get("/replenishment")
async def replenishments(service: Stock) -> list[ReplenishmentView]:
    await service.picking.warehouse()
    return [
        ReplenishmentView.model_validate(row) for row in await service.repo.pending()
    ]


@router.post("/replenishment/{identifier}/complete", status_code=204)
async def complete(
    identifier: UUID, service: Stock, user: Manager, cancel: bool = False
) -> Response:
    await service.complete(identifier, user.id, cancel)
    return Response(status_code=204)


@router.get("/cycle-counts")
async def counts(service: Stock) -> list[CountView]:
    await service.picking.warehouse()
    return [CountView.model_validate(row) for row in await service.repo.counts()]


@router.get("/slotting")
async def slotting(service: Stock) -> dict[str, object]:
    await service.picking.warehouse()
    snapshot = await service.repo.latest_slotting()
    if snapshot is None:
        return {"generated_at": None, "recommendations": []}
    return {
        "generated_at": snapshot.generated_at,
        "recommendations": snapshot.recommendations,
    }
