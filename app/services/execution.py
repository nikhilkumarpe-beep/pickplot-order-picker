from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from app.models import Warehouse
from app.repositories.execution import ExecutionRepository, WorkItem
from app.repositories.picking import PickingRepository
from app.schemas.execution import (
    OfflinePick,
    PickConfirmation,
    PickSubmission,
    SubstitutionPolicy,
)
from app.schemas.graph import Area, GraphLayout
from app.schemas.routing import RouteRequest, RouteResult
from app.services.errors import Conflict, InvalidConfiguration, MissingResource
from app.services.picking import PickingService
from app.services.routing import RoutingService


def alternatives(warehouse: Warehouse, sku: str) -> list[str]:
    policy = warehouse.rules.get("substitutions")
    if not isinstance(policy, dict):
        return []
    items = policy.get(sku)
    return (
        [item for item in items if isinstance(item, str) and item != sku]
        if isinstance(items, list)
        else []
    )


@dataclass(frozen=True)
class Marker:
    x: int
    y: int


@dataclass(frozen=True)
class FloorMap:
    floor: int
    paths: list[str]
    next_pick: Marker | None
    start: Marker | None
    aisles: list[tuple[Marker, Marker]]
    areas: list[Area]
    view_box: str


@dataclass(frozen=True)
class PickerView:
    warehouse: Warehouse
    task: WorkItem | None
    options: list[str]
    maps: list[FloorMap]
    navigation_error: str = ""
    drafts: list[OfflinePick] = field(default_factory=list)


def offline_drafts(warehouse: Warehouse, items: list[WorkItem]) -> list[OfflinePick]:
    return [
        OfflinePick(
            task=item.task.id,
            location=item.code,
            item=item.sku,
            quantity=item.task.quantity,
            options=alternatives(warehouse, item.sku),
            tote=item.task.tote,
            lot=item.lot,
            require_count=warehouse.rules.get("require_cycle_count") is True,
        )
        for item in items[:200]
    ]


def render_maps(layout: GraphLayout, route: RouteResult, code: str) -> list[FloorMap]:
    nodes = {node.id: node for node in layout.nodes}
    maps = []
    next_node = next(
        (node for node in nodes.values() if node.location_code == code), None
    )
    path = route.path
    if next_node is not None and next_node.id in path:
        path = path[: path.index(next_node.id) + 1]
    route_floors = list(dict.fromkeys(nodes[node].floor for node in path))
    for floor in route_floors:
        visible = [node for node in nodes.values() if node.floor == floor]
        areas = [area for area in layout.areas if area.floor == floor]
        x = min([point.x for point in visible] + [area.x for area in areas])
        y = min([point.y for point in visible] + [area.y for area in areas])
        width = max(
            16,
            max(
                [point.x for point in visible] + [area.x + area.width for area in areas]
            )
            - x,
        )
        height = max(
            16,
            max(
                [point.y for point in visible]
                + [area.y + area.height for area in areas]
            )
            - y,
        )
        aisles = [
            (
                Marker(nodes[edge.source].x, nodes[edge.source].y),
                Marker(nodes[edge.target].x, nodes[edge.target].y),
            )
            for edge in layout.edges
            if nodes[edge.source].floor == nodes[edge.target].floor == floor
        ]
        segments: list[list[str]] = []
        current: list[str] = []
        for identifier in path:
            node = nodes[identifier]
            if node.floor == floor:
                current.append(f"{node.x},{node.y}")
            elif current:
                segments.append(current)
                current = []
        if current:
            segments.append(current)
        marker = (
            Marker(next_node.x, next_node.y)
            if next_node and next_node.floor == floor
            else None
        )
        maps.append(
            FloorMap(
                floor,
                [" ".join(segment) for segment in segments],
                marker,
                Marker(nodes[path[0]].x, nodes[path[0]].y)
                if nodes[path[0]].floor == floor
                else None,
                aisles,
                areas,
                f"{x - 16} {y - 16} {width + 32} {height + 32}",
            )
        )
    return maps


class ExecutionService:
    def __init__(
        self,
        execution: ExecutionRepository,
        picking: PickingRepository,
        routing: RoutingService,
    ) -> None:
        self.execution = execution
        self.picking = picking
        self.routing = routing

    async def _warehouse(self) -> Warehouse:
        row = await self.picking.warehouse()
        if row is None:
            raise MissingResource("Warehouse not found.")
        return row

    async def next(self) -> PickerView:
        warehouse = await self._warehouse()
        work = await self.execution.next_group()
        if not work:
            return PickerView(warehouse, None, [], [])
        task = work[0]
        try:
            if warehouse.layout_graph is None:
                raise InvalidConfiguration(
                    "No published layout. Confirm using the location label."
                )
            layout = GraphLayout.model_validate(warehouse.layout_graph)
            if task.task.sequence is not None:
                route = await self.routing.ordered(
                    warehouse.id, [item.code for item in work]
                )
            else:
                request = RouteRequest(
                    locations=list(dict.fromkeys(item.code for item in work)),
                    algorithm="s_shape",
                    return_to_entry=False,
                )
                route = await self.routing.plan(warehouse.id, request)
                rank = {code: index for index, code in enumerate(route.pick_order)}
                work.sort(key=lambda item: rank[item.code])
            task = work[0]
            return PickerView(
                warehouse,
                task,
                alternatives(warehouse, task.sku),
                render_maps(layout, route, task.code),
                drafts=offline_drafts(warehouse, work),
            )
        except (InvalidConfiguration, ValueError):
            return PickerView(
                warehouse,
                task,
                alternatives(warehouse, task.sku),
                [],
                "No walking route is available for this pick. Follow the shelf label above.",
                offline_drafts(warehouse, work),
            )

    async def claim(self, worker_id: UUID) -> str:
        await self.execution.lock_worker()
        if await self.execution.next_group():
            return "You already have assigned work for this warehouse."
        claim = await PickingService(self.picking).claim(worker_id)
        return (
            "Pick group assigned." if claim else "No pick group is currently available."
        )

    async def confirm(self, task_id: UUID, data: PickSubmission) -> PickConfirmation:
        item = await self.execution.lock_task(task_id)
        if item is None:
            raise Conflict("This pick is no longer assigned to you.")
        if await self.execution.earlier_pick(item):
            raise Conflict("Confirm the earlier sequenced pick first.")
        if data.location != item.code:
            raise InvalidConfiguration("Wrong location. Scan " + item.code + ".")
        if data.mode != "substitute" and data.item != item.sku:
            raise InvalidConfiguration("Wrong item. Scan " + item.sku + ".")
        if data.mode == "short":
            if data.quantity >= item.task.quantity or not data.reason:
                raise InvalidConfiguration(
                    "Enter a quantity below the assigned amount and a short-pick reason."
                )
        else:
            if data.quantity != item.task.quantity:
                raise InvalidConfiguration(
                    f"Enter the exact assigned quantity of {item.task.quantity}."
                )
            if data.mode == "substitute" and not data.reason:
                raise InvalidConfiguration("Enter a substitution reason.")

        warehouse = await self._warehouse()
        sku_id = item.sku_id
        if data.mode == "substitute":
            if data.item not in alternatives(warehouse, item.sku):
                raise InvalidConfiguration(
                    "This substitution is not approved for the warehouse."
                )
            known = await self.picking.skus({data.item})
            sku_id = known.get(data.item, item.sku_id)
            if sku_id == item.sku_id:
                raise InvalidConfiguration("The approved substitute is unavailable.")

        stock = await self.execution.lock_stock(
            item.task.location_id, {item.sku_id, sku_id}
        )
        reserved = next(
            (
                row
                for row in stock
                if row.sku_id == item.sku_id
                and (
                    row.id == item.task.stock_id
                    if item.task.stock_id
                    else row.lot is None
                )
            ),
            None,
        )
        picked = (
            reserved
            if sku_id == item.sku_id
            else next(
                (row for row in stock if row.sku_id == sku_id and row.lot == data.lot),
                None,
            )
        )
        if reserved is None or reserved.reserved < item.task.quantity:
            raise Conflict("The task's inventory reservation is unavailable.")
        if picked is None or picked.lot != data.lot:
            raise InvalidConfiguration(
                "Scan the assigned lot or supply the substitute lot."
            )
        if (
            data.quantity
            and picked.expires_on
            and picked.expires_on < datetime.now(UTC).date()
        ):
            raise InvalidConfiguration("This lot expired. Record a short pick.")
        if sku_id != item.sku_id and picked.on_hand - picked.reserved < data.quantity:
            raise Conflict(
                "The substitute has insufficient available stock at this location."
            )
        if warehouse.rules.get("require_cycle_count") is True and data.counted is None:
            raise InvalidConfiguration(
                "Count the original pick face before confirming."
            )
        if data.counted is not None:
            if sku_id == item.sku_id and data.counted < data.quantity:
                raise InvalidConfiguration("Pick quantity exceeds the physical count.")
            self.execution.record_count(item, reserved, data.counted)
        reserved.reserved -= item.task.quantity
        picked.on_hand -= data.quantity
        self.execution.finish(
            item, picked, data.item, data.quantity, data.mode, data.reason
        )
        return PickConfirmation(
            task_id=item.task.id, mode=data.mode, item=data.item, quantity=data.quantity
        )


async def configure_substitutions(
    picking: PickingRepository,
    policy: SubstitutionPolicy,
    worker_id: UUID,
) -> SubstitutionPolicy:
    warehouse = await picking.warehouse(lock=True)
    if warehouse is None:
        raise MissingResource("Warehouse not found.")
    codes = set(policy.substitutions)
    for source, values in policy.substitutions.items():
        if (
            not 1 <= len(values) <= 20
            or source in values
            or len(set(values)) != len(values)
        ):
            raise InvalidConfiguration(
                "Each substitution list needs 1–20 unique alternatives to the original SKU."
            )
        codes.update(values)
    known = await picking.skus(codes)
    if codes - known.keys():
        raise InvalidConfiguration("Substitution policy contains an unknown SKU.")
    warehouse.rules = warehouse.rules | {"substitutions": policy.substitutions}
    picking.audit(
        worker_id,
        "picking.substitutions_configured",
        "warehouse",
        warehouse.id,
        {"policies": len(policy.substitutions)},
    )
    return policy
