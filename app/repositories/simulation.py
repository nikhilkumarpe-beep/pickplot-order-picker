from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Location, Order, OrderLine, SimulationRun, Task
from app.schemas.simulation import ReplayOrder, ReplayStop
from app.services.errors import InvalidConfiguration


class SimulationRepository:
    def __init__(self, session: AsyncSession, tenant: UUID, warehouse: UUID) -> None:
        self.session = session
        self.tenant = tenant
        self.warehouse = warehouse

    async def demand(self, day: date) -> list[ReplayOrder]:
        start = datetime.combine(day, datetime.min.time(), UTC)
        end = start + timedelta(days=1)
        query = (
            select(Order, OrderLine.id, Location.code, Location.zone_id)
            .join(
                OrderLine,
                and_(
                    OrderLine.tenant_id == Order.tenant_id,
                    OrderLine.warehouse_id == Order.warehouse_id,
                    OrderLine.order_id == Order.id,
                ),
            )
            .join(
                Task,
                and_(
                    Task.tenant_id == OrderLine.tenant_id,
                    Task.warehouse_id == OrderLine.warehouse_id,
                    Task.order_line_id == OrderLine.id,
                ),
            )
            .join(
                Location,
                and_(
                    Location.tenant_id == Task.tenant_id,
                    Location.warehouse_id == Task.warehouse_id,
                    Location.id == Task.location_id,
                ),
            )
            .where(
                Order.tenant_id == self.tenant,
                Order.warehouse_id == self.warehouse,
                Order.received_at >= start,
                Order.received_at < end,
                Order.status != "cancelled",
                Task.status != "cancelled",
            )
            .order_by(Order.received_at, Order.id, OrderLine.id, Task.id)
            .limit(3001)
        )
        result = (await self.session.execute(query)).tuples().all()
        if len(result) > 3000:
            raise InvalidConfiguration(
                "Select a day with at most 3,000 allocated stops."
            )
        orders: dict[UUID, tuple[Order, list[ReplayStop]]] = {}
        for order, line, code, zone in result:
            orders.setdefault(order.id, (order, []))[1].append(
                ReplayStop(location=code, zone=str(zone), line=str(line))
            )
        if not orders:
            raise InvalidConfiguration(
                "No allocated orders were received on the selected UTC date."
            )
        if len(orders) > 750:
            raise InvalidConfiguration("Select a day containing at most 750 orders.")
        return [
            ReplayOrder(
                ref=order.external_ref,
                arrival_seconds=(order.received_at - start).total_seconds(),
                due_seconds=(order.due_at - start).total_seconds()
                if order.due_at
                else None,
                priority=order.priority,
                stops=stops,
            )
            for order, stops in orders.values()
        ]

    async def get(self, identifier: UUID) -> SimulationRun | None:
        rows = await self.session.scalars(
            select(SimulationRun).where(
                SimulationRun.tenant_id == self.tenant,
                SimulationRun.warehouse_id == self.warehouse,
                SimulationRun.id == identifier,
            )
        )
        return rows.one_or_none()

    async def recent(self) -> list[SimulationRun]:
        return list(
            await self.session.scalars(
                select(SimulationRun)
                .where(
                    SimulationRun.tenant_id == self.tenant,
                    SimulationRun.warehouse_id == self.warehouse,
                )
                .order_by(SimulationRun.created_at.desc())
                .limit(12)
            )
        )


async def pending_runs(session: AsyncSession, now: datetime) -> list[UUID]:
    return list(
        await session.scalars(
            select(SimulationRun.id)
            .where(
                or_(
                    SimulationRun.status == "queued",
                    and_(
                        SimulationRun.status == "running",
                        SimulationRun.lease_until <= now,
                    ),
                )
            )
            .order_by(SimulationRun.created_at)
            .limit(40)
        )
    )


async def lock_run(session: AsyncSession, identifier: UUID) -> SimulationRun | None:
    rows = await session.scalars(
        select(SimulationRun).where(SimulationRun.id == identifier).with_for_update()
    )
    return rows.one_or_none()
