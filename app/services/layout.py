from uuid import UUID

from starlette.concurrency import run_in_threadpool

from app.models import Warehouse
from app.repositories.layout import LayoutRepository
from app.schemas.graph import (
    GraphLayout,
    LayoutDraft,
    LayoutImport,
    LayoutPreview,
    LayoutReport,
    LayoutSave,
    LayoutState,
)
from app.schemas.layout import LocationCreate, LocationView, WarehouseView, ZoneView
from app.services.errors import Conflict, InvalidConfiguration, MissingResource
from app.services.graph import graph
from app.services.layout_import import parse_import
from app.services.naming import location_rule


class LayoutService:
    def __init__(self, repository: LayoutRepository) -> None:
        self.repository = repository

    async def warehouses(self) -> list[WarehouseView]:
        return [
            WarehouseView.model_validate(row)
            for row in await self.repository.warehouses()
        ]

    async def _warehouse(self, warehouse_id: UUID, *, lock: bool = False) -> Warehouse:
        row = await self.repository.warehouse(warehouse_id, lock=lock)
        if row is None:
            raise MissingResource("Warehouse not found.")
        return row

    async def warehouse(self, warehouse_id: UUID) -> WarehouseView:
        return WarehouseView.model_validate(await self._warehouse(warehouse_id))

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
        warehouse = await self._warehouse(warehouse_id, lock=True)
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

    async def _state(self, row: Warehouse) -> LayoutState:
        return LayoutState(
            pattern=row.location_pattern,
            revision=row.layout_revision,
            graph=GraphLayout.model_validate(row.layout_graph)
            if row.layout_graph is not None
            else None,
            registered_locations=[
                location.code for location in await self.repository.locations(row.id)
            ],
        )

    async def layout(self, warehouse_id: UUID) -> LayoutState:
        return await self._state(await self._warehouse(warehouse_id))

    async def _report(self, warehouse_id: UUID, draft: LayoutDraft) -> LayoutReport:
        rule = location_rule(draft.pattern)
        registered = {
            location.code for location in await self.repository.locations(warehouse_id)
        }
        report = (await run_in_threadpool(graph, draft.graph)).report
        incompatible = sorted(code for code in registered if not rule.fullmatch(code))
        if incompatible:
            report.errors.append(
                f"{len(incompatible)} registered locations do not match the proposed pattern. First: {incompatible[0]}."
            )
        for node in draft.graph.nodes:
            if node.location_code and node.location_code not in registered:
                report.errors.append(
                    f"Location {node.location_code} is not registered in this warehouse."
                )
        return report

    async def validate(self, warehouse_id: UUID, draft: LayoutDraft) -> LayoutReport:
        await self._warehouse(warehouse_id)
        return await self._report(warehouse_id, draft)

    async def import_layout(
        self, warehouse_id: UUID, payload: LayoutImport
    ) -> LayoutPreview:
        row = await self._warehouse(warehouse_id)
        candidate = await run_in_threadpool(parse_import, payload)
        report = await self._report(
            warehouse_id, LayoutDraft(pattern=row.location_pattern, graph=candidate)
        )
        return LayoutPreview(graph=candidate, report=report)

    async def save(
        self, warehouse_id: UUID, data: LayoutSave, worker_id: UUID
    ) -> LayoutState:
        row = await self._warehouse(warehouse_id, lock=True)
        if row.layout_revision != data.revision:
            raise Conflict("Layout changed. Reload before saving.")
        report = await self._report(warehouse_id, data)
        if report.errors:
            raise InvalidConfiguration(report.errors[0])
        await self.repository.store_graph(row, data, worker_id)
        return await self._state(row)
