import re
from uuid import UUID

from app.repositories.layout import LayoutRepository
from app.schemas.layout import LocationCreate, LocationView, WarehouseView, ZoneView
from app.services.errors import Conflict, InvalidConfiguration, MissingResource

_TOKEN = re.compile(
    r"(?P<literal>[A-Z0-9-]+)|\{(?P<kind>[LD]):(?P<count>[1-9]|1[0-2])\}"
)


def location_rule(pattern: str) -> re.Pattern[str]:
    offset = 0
    parts = []
    width = 0
    for match in _TOKEN.finditer(pattern):
        if match.start() != offset:
            raise InvalidConfiguration("Invalid warehouse location pattern.")
        offset = match.end()
        literal = match["literal"]
        if literal:
            width += len(literal)
            parts.append(re.escape(literal))
        else:
            count = int(match["count"])
            width += count
            alphabet = "[A-Z]" if match["kind"] == "L" else "[0-9]"
            parts.append(f"{alphabet}{{{count}}}")
    if offset != len(pattern) or not 1 <= width <= 64:
        raise InvalidConfiguration("Invalid warehouse location pattern.")
    return re.compile("".join(parts), re.ASCII)


class LayoutService:
    def __init__(self, repository: LayoutRepository) -> None:
        self.repository = repository

    async def warehouses(self) -> list[WarehouseView]:
        return [
            WarehouseView.model_validate(row)
            for row in await self.repository.warehouses()
        ]

    async def warehouse(self, warehouse_id: UUID) -> WarehouseView:
        row = await self.repository.warehouse(warehouse_id)
        if row is None:
            raise MissingResource("Warehouse not found.")
        return WarehouseView.model_validate(row)

    async def zones(self, warehouse_id: UUID) -> list[ZoneView]:
        await self.warehouse(warehouse_id)
        return [
            ZoneView.model_validate(row)
            for row in await self.repository.zones(warehouse_id)
        ]

    async def locations(self, warehouse_id: UUID) -> list[LocationView]:
        await self.warehouse(warehouse_id)
        return [
            LocationView.model_validate(row)
            for row in await self.repository.locations(warehouse_id)
        ]

    async def create_location(
        self,
        warehouse_id: UUID,
        zone_id: UUID,
        values: LocationCreate,
        worker_id: UUID,
    ) -> LocationView:
        warehouse = await self.warehouse(warehouse_id)
        if await self.repository.zone(warehouse_id, zone_id) is None:
            raise MissingResource("Zone not found.")
        if not location_rule(warehouse.location_pattern).fullmatch(values.code):
            raise InvalidConfiguration(
                f"Location code must match {warehouse.location_pattern}."
            )
        row = await self.repository.create_location(
            warehouse_id, zone_id, values, worker_id
        )
        if row is None:
            raise Conflict("Location code already exists in this warehouse.")
        return LocationView.model_validate(row)
