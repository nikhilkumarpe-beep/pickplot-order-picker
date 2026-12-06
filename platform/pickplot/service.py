import secrets
from uuid import UUID

from pydantic import Field, TypeAdapter

from pickplot.domain import Label, Model, RoutePlan, RouteRequest, Warehouse, plan
from pickplot.repository import (
    TenantRepository,
    WarehouseRecord,
    WarehouseRepository,
    WarehouseSummary,
)


class UnknownTenant(Exception):
    pass


class UnknownWarehouse(Exception):
    pass


class StaleRevision(Exception):
    pass


class InvalidRoute(Exception):
    pass


class Revision(Model):
    revision: int = Field(ge=1)
    config: Warehouse


class RoutePreview(RoutePlan):
    revision: int


class TenantService:
    def __init__(self, tenants: TenantRepository) -> None:
        self.tenants = tenants

    async def authenticate(self, key: str) -> UUID:
        if len(key) == 43:
            tenant_id = await self.tenants.identify(key)
            if tenant_id is not None:
                return tenant_id
        raise UnknownTenant("Invalid tenant key.")

    def provision(self, name: str) -> str:
        validated = TypeAdapter(Label).validate_python(name)
        key = secrets.token_urlsafe(32)
        self.tenants.create(validated, key)
        return key


class WarehouseService:
    def __init__(self, warehouses: WarehouseRepository) -> None:
        self.warehouses = warehouses

    async def list(self) -> list[WarehouseSummary]:
        return await self.warehouses.list()

    async def read(self, identifier: UUID) -> WarehouseRecord:
        row = await self.warehouses.read(identifier)
        if row is None:
            raise UnknownWarehouse("Warehouse not found.")
        return row

    async def create(self, config: Warehouse) -> WarehouseRecord:
        return await self.warehouses.create(config)

    async def update(self, identifier: UUID, payload: Revision) -> WarehouseRecord:
        row = await self.warehouses.update(identifier, payload.revision, payload.config)
        if row is not None:
            return row
        await self.read(identifier)
        raise StaleRevision("The configuration changed. Reload before saving.")

    async def route(self, identifier: UUID, payload: RouteRequest) -> RoutePreview:
        row = await self.read(identifier)
        try:
            result = plan(row.config, payload)
        except ValueError as error:
            raise InvalidRoute(str(error)) from error
        return RoutePreview(
            revision=row.revision,
            path=result.path,
            pick_order=result.pick_order,
            cost=result.cost,
        )
