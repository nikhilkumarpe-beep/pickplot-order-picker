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
    StockCount,
    Task,
    Worker,
    Zone,
)


@dataclass(frozen=True)
class WorkItem:
    task: Task
    sku: str
    sku_id: UUID
    code: str
    order_ref: str
    lot: str | None
    product_name: str
    zone_name: str
    floor: int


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

    def _assigned(
        self,
    ) -> Select[tuple[Task, str, UUID, str, str, str | None, str, str, int]]:
        return (
            select(
                Task,
                SKU.code,
                SKU.id,
                Location.code,
                Order.external_ref,
                Inventory.lot,
                SKU.name,
                Zone.name,
                Location.level,
            )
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
            .join(
                Zone,
                (Location.tenant_id == Zone.tenant_id)
                & (Location.warehouse_id == Zone.warehouse_id)
                & (Location.zone_id == Zone.id),
            )
            .outerjoin(
                Inventory,
                (Inventory.tenant_id == Task.tenant_id)
                & (Inventory.id == Task.stock_id),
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
    ) -> list[Inventory]:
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
        return list(await self.session.scalars(query))

    def record_count(self, item: WorkItem, stock: Inventory, counted: int) -> None:
        self.session.add(
            StockCount(
                tenant_id=self.tenant_id,
                warehouse_id=self.warehouse_id,
                worker_id=self.worker_id,
                task_id=item.task.id,
                stock_id=stock.id,
                expected=stock.on_hand,
                counted=counted,
            )
        )

    async def earlier_pick(self, item: WorkItem) -> bool:
        if item.task.sequence is None:
            return False
        return (
            await self.session.scalar(
                select(Task.id)
                .where(
                    Task.tenant_id == self.tenant_id,
                    Task.warehouse_id == self.warehouse_id,
                    Task.pick_group_id == item.task.pick_group_id,
                    Task.status == "assigned",
                    Task.sequence < item.task.sequence,
                )
                .limit(1)
            )
        ) is not None

    def finish(
        self,
        item: WorkItem,
        stock: Inventory,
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
                sku_id=stock.sku_id,
                stock_id=stock.id,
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
                    "lot": stock.lot,
                    "stock_id": str(stock.id),
                    "expected": item.sku,
                    "picked": code,
                    "requested_quantity": item.task.quantity,
                    "quantity": quantity,
                    "reason": reason,
                },
            )
        )
