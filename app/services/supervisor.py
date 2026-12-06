from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from app.models import Order, PickGroup, PickOutcome, PickWave, Warehouse
from app.repositories.picking import PickingRepository
from app.repositories.supervisor import SupervisorRepository
from app.schemas.graph import GraphLayout
from app.services.errors import Conflict, MissingResource
from app.services.picking import PickingService


@dataclass(frozen=True)
class HeatCell:
    label: str
    count: int
    intensity: int


@dataclass(frozen=True)
class Dashboard:
    warehouse: Warehouse
    status: dict[str, int]
    lines: int
    accuracy: float | None
    risk: int
    orders: list[tuple[Order, str]]
    positions: list[tuple[str, str, datetime]]
    heat: list[HeatCell]
    exceptions: list[tuple[PickOutcome, str]]
    held: list[tuple[PickGroup, list[str]]]
    now: datetime
    cutoff: datetime


def heatmap(warehouse: Warehouse, traffic: dict[str, int]) -> list[HeatCell]:
    counts: Counter[str] = Counter()
    locations: dict[str, list[str]] = {}
    if warehouse.layout_graph:
        plan = GraphLayout.model_validate(warehouse.layout_graph)
        nodes = {node.id: node for node in plan.nodes}
        for edge in plan.edges:
            if edge.kind != "aisle":
                continue
            a, b = nodes[edge.source], nodes[edge.target]
            endpoints = sorted((a.id, b.id))
            label = f"Floor {a.floor} · {' ↔ '.join(endpoints)}"
            for node in (a, b):
                if node.location_code:
                    locations.setdefault(node.location_code, []).append(label)
            counts.setdefault(label, 0)
    for code, count in traffic.items():
        segments = locations.get(code)
        counts[min(segments) if segments else code] += count
    maximum = max(counts.values(), default=0) or 1
    return [
        HeatCell(label, count, round(100 * count / maximum))
        for label, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


class SupervisorService:
    def __init__(
        self, repository: SupervisorRepository, picking: PickingRepository
    ) -> None:
        self.repo = repository
        self.picking = picking

    async def snapshot(self) -> Dashboard:
        warehouse = await PickingService(self.picking).warehouse()
        now = datetime.now(UTC)
        minutes = warehouse.rules.get("sla_risk_minutes")
        cutoff = now + timedelta(
            minutes=minutes if type(minutes) is int and 1 <= minutes <= 1440 else 60
        )
        hour = now - timedelta(hours=1)
        status, risk, orders = await self.repo.order_status(now, cutoff)
        lines, total, exact = await self.repo.productivity(hour)
        held = await self.repo.held()
        references = await self.repo.held_references([group.id for group in held])
        return Dashboard(
            warehouse,
            status,
            lines,
            round(100 * exact / total, 1) if total else None,
            risk,
            orders,
            await self.repo.positions(hour),
            heatmap(warehouse, await self.repo.traffic(now - timedelta(minutes=15))),
            await self.repo.exceptions(),
            [(group, references.get(group.id, [])) for group in held],
            now,
            cutoff,
        )

    async def release(self, name: str, groups: list[UUID], user: UUID) -> None:
        await PickingService(self.picking).warehouse()
        rows = await self.repo.held(groups)
        if len(rows) != len(groups):
            raise Conflict(
                "One or more groups are unavailable. Reload before releasing."
            )
        wave_id = uuid4()
        self.repo.session.add(
            PickWave(
                id=wave_id,
                tenant_id=self.repo.tenant_id,
                warehouse_id=self.repo.warehouse_id,
                name=name,
                released_by=user,
            )
        )
        await self.repo.session.flush()
        for row in rows:
            row.on_hold = False
            row.wave_id = wave_id
        self.picking.audit(
            user,
            "wave.released",
            "wave",
            wave_id,
            {"name": name, "groups": [str(row.id) for row in rows]},
        )

    async def prioritize(
        self, identifier: UUID, priority: int, reason: str, user: UUID
    ) -> None:
        row = await self.repo.order(identifier)
        if row is None:
            raise MissingResource("Order not found.")
        if row.status != "open" or await self.repo.finished(identifier):
            raise Conflict("Only open orders can be reprioritized.")
        previous, row.priority = row.priority, priority
        self.picking.audit(
            user,
            "order.priority_changed",
            "order",
            identifier,
            {"from": previous, "to": priority, "reason": reason},
        )

    async def acknowledge(self, identifier: UUID, user: UUID) -> None:
        row = await self.repo.exception(identifier)
        if row is None:
            raise MissingResource("Exception not found.")
        if row.reviewed_at is None:
            row.reviewed_at, row.reviewed_by = datetime.now(UTC), user
            self.picking.audit(
                user, "exception.reviewed", "pick_outcome", identifier, {}
            )
