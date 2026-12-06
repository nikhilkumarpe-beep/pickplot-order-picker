from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.models import (
    SKU,
    AuditLog,
    Inventory,
    Location,
    Order,
    OrderLine,
    PickOutcome,
    Task,
    Worker,
)


@dataclass(frozen=True)
class WorkItem:
    task: Task
    sku: str
    sku_id: UUID
    code: str
    order_ref: str


class ExecutionRepository:
    def __init__(
        self,
        session: AsyncSession,
        tenant_id: UUID,
        warehouse_id: UUID,
        worker_id: UUID,
    ) -> None:
        self.session = session
        self.tenant_id = tenant_id
        self.warehouse_id = warehouse_id
        self.worker_id = worker_id

    def _assigned(self) -> Select[tuple[Task, str, UUID, str, str]]:
        return (
            select(Task, SKU.code, SKU.id, Location.code, Order.external_ref)
            .join(
                OrderLine,
                (Task.tenant_id == OrderLine.tenant_id)
                & (Task.warehouse_id == OrderLine.warehouse_id)
                & (Task.order_line_id == OrderLine.id),
            )
            .join(
                Order,
                (OrderLine.tenant_id == Order.tenant_id)
                & (OrderLine.warehouse_id == Order.warehouse_id)
                & (OrderLine.order_id == Order.id),
            )
            .join(
                SKU,
                (OrderLine.tenant_id == SKU.tenant_id) & (OrderLine.sku_id == SKU.id),
            )
            .join(
                Location,
                (Task.tenant_id == Location.tenant_id)
                & (Task.warehouse_id == Location.warehouse_id)
                & (Task.location_id == Location.id),
            )
            .where(
                Task.tenant_id == self.tenant_id,
                Task.warehouse_id == self.warehouse_id,
                Task.worker_id == self.worker_id,
                Task.status == "assigned",
            )
        )

    async def lock_worker(self) -> None:
        await self.session.execute(
            select(Worker.id)
            .where(Worker.id == self.worker_id, Worker.tenant_id == self.tenant_id)
            .with_for_update()
        )

    async def next_group(self) -> list[WorkItem]:
        first = (
            (
                await self.session.execute(
                    self._assigned()
                    .order_by(Task.sequence.asc().nulls_last(), Task.id)
                    .limit(1)
                )
            )
            .tuples()
            .one_or_none()
        )
        if first is None:
            return []
        task = first[0]
        if task.pick_group_id is None:
            return [WorkItem(*first)]
        rows = await self.session.execute(
            self._assigned()
            .where(Task.pick_group_id == task.pick_group_id)
            .order_by(Task.sequence.asc().nulls_last(), Task.id)
        )
        return [WorkItem(*row) for row in rows.tuples()]

    async def lock_task(self, task_id: UUID) -> WorkItem | None:
        result = await self.session.execute(
            self._assigned().where(Task.id == task_id).with_for_update(of=Task)
        )
        row = result.tuples().one_or_none()
        return WorkItem(*row) if row else None

    async def lock_stock(
        self, location_id: UUID, sku_ids: set[UUID]
    ) -> dict[UUID, Inventory]:
        query = (
            select(Inventory)
            .where(
                Inventory.tenant_id == self.tenant_id,
                Inventory.location_id == location_id,
                Inventory.sku_id.in_(sku_ids),
            )
            .order_by(Inventory.sku_id, Inventory.id)
            .with_for_update(of=Inventory)
        )
        return {stock.sku_id: stock for stock in await self.session.scalars(query)}

    def finish(
        self,
        item: WorkItem,
        sku_id: UUID,
        code: str,
        quantity: int,
        mode: str,
        reason: str,
    ) -> None:
        item.task.status = "completed"
        self.session.add(
            PickOutcome(
                tenant_id=self.tenant_id,
                warehouse_id=self.warehouse_id,
                task_id=item.task.id,
                worker_id=self.worker_id,
                sku_id=sku_id,
                quantity=quantity,
                mode=mode,
                reason=reason or None,
            )
        )
        self.session.add(
            AuditLog(
                tenant_id=self.tenant_id,
                worker_id=self.worker_id,
                action="pick." + mode,
                entity_type="task",
                entity_id=item.task.id,
                details={
                    "location": item.code,
                    "expected": item.sku,
                    "picked": code,
                    "requested_quantity": item.task.quantity,
                    "quantity": quantity,
                    "reason": reason,
                },
            )
        )
