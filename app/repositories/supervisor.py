from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.models import Location, Order, OrderLine, PickGroup, PickOutcome, Task, Worker


class SupervisorRepository:
    def __init__(
        self, session: AsyncSession, tenant_id: UUID, warehouse_id: UUID
    ) -> None:
        self.session = session
        self.tenant_id = tenant_id
        self.warehouse_id = warehouse_id

    def _orders(self) -> Select[tuple[Order]]:
        return select(Order).where(
            Order.tenant_id == self.tenant_id, Order.warehouse_id == self.warehouse_id
        )

    def _groups(self) -> Select[tuple[PickGroup]]:
        return (
            select(PickGroup)
            .where(
                PickGroup.tenant_id == self.tenant_id,
                PickGroup.warehouse_id == self.warehouse_id,
                PickGroup.on_hold.is_(True),
                PickGroup.claimed_at.is_(None),
            )
            .order_by(PickGroup.created_at, PickGroup.id)
        )

    def _outcomes(self) -> Select[tuple[PickOutcome]]:
        return (
            select(PickOutcome)
            .select_from(PickOutcome)
            .where(
                PickOutcome.tenant_id == self.tenant_id,
                PickOutcome.warehouse_id == self.warehouse_id,
            )
        )

    async def order_status(
        self, now: datetime, cutoff: datetime
    ) -> tuple[dict[str, int], int, list[tuple[Order, str]]]:
        progress = (
            select(
                OrderLine.order_id.label("order_id"),
                func.count(Task.id).label("total"),
                func.count(Task.id)
                .filter(Task.status == "completed")
                .label("finished"),
                func.count(Task.id)
                .filter(Task.status.in_(("assigned", "completed")))
                .label("started"),
            )
            .join(
                Task,
                and_(
                    Task.tenant_id == OrderLine.tenant_id,
                    Task.warehouse_id == OrderLine.warehouse_id,
                    Task.order_line_id == OrderLine.id,
                ),
            )
            .where(
                OrderLine.tenant_id == self.tenant_id,
                OrderLine.warehouse_id == self.warehouse_id,
            )
            .group_by(OrderLine.order_id)
            .subquery()
        )
        state = case(
            (Order.status != "open", Order.status),
            (
                and_(progress.c.total > 0, progress.c.total == progress.c.finished),
                "completed",
            ),
            (progress.c.started > 0, "in progress"),
            else_="queued",
        ).label("state")
        scoped = self._orders().outerjoin(progress, progress.c.order_id == Order.id)
        statuses = scoped.with_only_columns(Order.id, Order.due_at, state).subquery()
        at_risk = statuses.c.state.in_(("queued", "in progress")) & (
            statuses.c.due_at <= cutoff
        )
        stats = await self.session.execute(
            select(
                statuses.c.state, func.count(), func.count().filter(at_risk)
            ).group_by(statuses.c.state)
        )
        counts: dict[str, int] = {}
        risk = 0
        for status, count, risky in stats.tuples():
            counts[status] = count
            risk += risky

        result = await self.session.execute(
            scoped.add_columns(state)
            .order_by(
                case((Order.due_at <= now, 0), (Order.due_at <= cutoff, 1), else_=2),
                Order.priority.desc(),
                Order.due_at.asc().nulls_last(),
                Order.external_ref,
            )
            .limit(50)
        )
        return counts, risk, [(order, status) for order, status in result.tuples()]

    async def productivity(self, since: datetime) -> tuple[int, int, int]:
        recent_outcomes = (
            self._outcomes()
            .with_only_columns(
                func.count(PickOutcome.id),
                func.count(PickOutcome.id).filter(PickOutcome.mode == "complete"),
            )
            .where(PickOutcome.created_at >= since)
        )
        total, exact = (await self.session.execute(recent_outcomes)).tuples().one()
        task_outcome = and_(
            PickOutcome.tenant_id == Task.tenant_id,
            PickOutcome.warehouse_id == Task.warehouse_id,
            PickOutcome.task_id == Task.id,
        )
        candidate_lines = (
            select(Task.order_line_id)
            .join(PickOutcome, task_outcome)
            .where(
                Task.tenant_id == self.tenant_id,
                Task.warehouse_id == self.warehouse_id,
                PickOutcome.created_at >= since,
            )
        )
        finished_lines = (
            select(Task.order_line_id)
            .outerjoin(PickOutcome, task_outcome)
            .where(
                Task.tenant_id == self.tenant_id,
                Task.warehouse_id == self.warehouse_id,
                Task.order_line_id.in_(candidate_lines),
            )
            .group_by(Task.order_line_id)
            .having(func.count(Task.id) == func.count(PickOutcome.id))
            .subquery()
        )
        lines = await self.session.scalar(
            select(func.count()).select_from(finished_lines)
        )
        return lines or 0, total, exact

    async def positions(self, since: datetime) -> list[tuple[str, str, datetime]]:
        query = self._outcomes().with_only_columns(
            Worker.display_name, Location.code, PickOutcome.created_at
        )
        query = (
            self._activity(query)
            .join(
                Worker,
                (Worker.tenant_id == PickOutcome.tenant_id)
                & (Worker.id == PickOutcome.worker_id),
            )
            .where(PickOutcome.created_at >= since, Worker.active.is_(True))
        )
        rows = await self.session.execute(
            query.distinct(PickOutcome.worker_id)
            .order_by(
                PickOutcome.worker_id,
                PickOutcome.created_at.desc(),
                PickOutcome.id.desc(),
            )
            .limit(200)
        )
        return [(name, code, time) for name, code, time in rows.tuples()]

    def _activity[T: tuple[Any, ...]](self, query: Select[T]) -> Select[T]:
        return query.join(
            Task,
            (Task.tenant_id == PickOutcome.tenant_id)
            & (Task.warehouse_id == PickOutcome.warehouse_id)
            & (Task.id == PickOutcome.task_id),
        ).join(
            Location,
            (Location.tenant_id == Task.tenant_id)
            & (Location.warehouse_id == Task.warehouse_id)
            & (Location.id == Task.location_id),
        )

    async def traffic(self, since: datetime) -> dict[str, int]:
        query = (
            self._activity(
                self._outcomes().with_only_columns(
                    Location.code, func.count(PickOutcome.id)
                )
            )
            .where(PickOutcome.created_at >= since)
            .group_by(Location.code)
        )
        return {
            code: count for code, count in (await self.session.execute(query)).tuples()
        }

    async def exceptions(self) -> list[tuple[PickOutcome, str]]:
        query = self._activity(self._outcomes().add_columns(Location.code)).where(
            PickOutcome.mode != "complete", PickOutcome.reviewed_at.is_(None)
        )
        rows = await self.session.execute(
            query.order_by(PickOutcome.created_at, PickOutcome.id).limit(50)
        )
        return [(outcome, code) for outcome, code in rows.tuples()]

    async def held(self, ids: list[UUID] | None = None) -> list[PickGroup]:
        query = self._groups()
        if ids is not None:
            query = query.where(PickGroup.id.in_(ids)).with_for_update(of=PickGroup)
        else:
            query = query.limit(50)
        return list(await self.session.scalars(query))

    async def held_references(self, ids: list[UUID]) -> dict[UUID, list[str]]:
        rows = await self.session.execute(
            select(Task.pick_group_id, Order.external_ref)
            .join(
                OrderLine,
                and_(
                    OrderLine.tenant_id == Task.tenant_id,
                    OrderLine.warehouse_id == Task.warehouse_id,
                    OrderLine.id == Task.order_line_id,
                ),
            )
            .join(
                Order,
                and_(
                    Order.tenant_id == OrderLine.tenant_id,
                    Order.warehouse_id == OrderLine.warehouse_id,
                    Order.id == OrderLine.order_id,
                ),
            )
            .where(
                Task.tenant_id == self.tenant_id,
                Task.warehouse_id == self.warehouse_id,
                Task.pick_group_id.in_(ids),
            )
            .distinct()
            .order_by(Task.pick_group_id, Order.external_ref)
        )
        refs: dict[UUID, list[str]] = {}
        for group, ref in rows.tuples():
            if group is not None:
                refs.setdefault(group, []).append(ref)
        return refs

    async def finished(self, identifier: UUID) -> bool:
        tasks = await self.session.execute(
            select(
                func.count(Task.id),
                func.count(Task.id).filter(Task.status == "completed"),
            )
            .join(
                OrderLine,
                and_(
                    OrderLine.tenant_id == Task.tenant_id,
                    OrderLine.warehouse_id == Task.warehouse_id,
                    OrderLine.id == Task.order_line_id,
                ),
            )
            .where(
                Task.tenant_id == self.tenant_id,
                Task.warehouse_id == self.warehouse_id,
                OrderLine.order_id == identifier,
            )
        )
        total, completed = tasks.tuples().one()
        return total > 0 and total == completed

    async def order(self, identifier: UUID) -> Order | None:
        return (
            await self.session.scalars(
                self._orders().where(Order.id == identifier).with_for_update(of=Order)
            )
        ).one_or_none()

    async def exception(self, identifier: UUID) -> PickOutcome | None:
        return (
            await self.session.scalars(
                self._outcomes()
                .where(PickOutcome.id == identifier, PickOutcome.mode != "complete")
                .with_for_update(of=PickOutcome)
            )
        ).one_or_none()
