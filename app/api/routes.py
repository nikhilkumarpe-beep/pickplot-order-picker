from uuid import UUID

from fastapi import APIRouter

from app.api.dependencies import Auth, Current, Layout, Manager
from app.schemas.auth import Identity, Login, Token
from app.schemas.layout import LocationCreate, LocationView, WarehouseView, ZoneView

router = APIRouter(prefix="/api/v1")


@router.post("/auth/token")
async def login(data: Login, service: Auth) -> Token:
    return Token(access_token=await service.login(data))


@router.get("/auth/me")
async def whoami(user: Current) -> Identity:
    return user


@router.get("/warehouses")
async def warehouses(service: Layout) -> list[WarehouseView]:
    return await service.warehouses()


@router.get("/warehouses/{warehouse_id}")
async def warehouse(warehouse_id: UUID, service: Layout) -> WarehouseView:
    return await service.warehouse(warehouse_id)


@router.get("/warehouses/{warehouse_id}/zones")
async def zones(warehouse_id: UUID, service: Layout) -> list[ZoneView]:
    return await service.zones(warehouse_id)


@router.get("/warehouses/{warehouse_id}/locations")
async def locations(warehouse_id: UUID, service: Layout) -> list[LocationView]:
    return await service.locations(warehouse_id)


@router.post("/warehouses/{warehouse_id}/zones/{zone_id}/locations", status_code=201)
async def create_location(
    warehouse_id: UUID,
    zone_id: UUID,
    data: LocationCreate,
    service: Layout,
    user: Manager,
) -> LocationView:
    return await service.create_location(warehouse_id, zone_id, data, user.id)
