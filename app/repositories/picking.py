from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    SKU,
    AuditLog,
    IngestionReceipt,
    Inventory,
    Location,
    Order,
    OrderLine,
    PickGroup,
    Task,
    Warehouse,
    Zone,
)
from app.schemas.picking import IncomingOrder, PickingConfiguration


@dataclass(frozen=True)
class QueuedTask:
    row: Task
    sku: str
    location_code: str
    order_ref: str


class PickingRepository:
    def __init__(
        self, session: AsyncSession, tenant_id: UUID, warehouse_id: UUID
    ) -> None:
        self.session = session
        self.tenant_id = tenant_id
        self.warehouse_id = warehouse_id

    async def warehouse(self, *, lock: bool = False) -> Warehouse | None:
        query = select(Warehouse).where(
            Warehouse.tenant_id == self.tenant_id, Warehouse.id == self.warehouse_id
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return (await self.session.scalars(query)).one_or_none()

    async def start_receipt(
        self, key: str, request_hash: str
    ) -> tuple[IngestionReceipt, bool]:
        statement = (
            insert(IngestionReceipt)
            .values(
                tenant_id=self.tenant_id,
                warehouse_id=self.warehouse_id,
                key=key,
                request_hash=request_hash,
            )
            .on_conflict_do_nothing(index_elements=["tenant_id", "warehouse_id", "key"])
            .returning(IngestionReceipt)
        )
        created = (await self.session.scalars(statement)).one_or_none()
        if created is not None:
            return created, True
        # The conflicting insert waits for the winning transaction. This new
        # statement sees the committed receipt under PostgreSQL READ COMMITTED.
        existing = (
            await self.session.scalars(
                select(IngestionReceipt).where(
                    IngestionReceipt.tenant_id == self.tenant_id,
                    IngestionReceipt.warehouse_id == self.warehouse_id,
                    IngestionReceipt.key == key,
                )
            )
        ).one()
        return existing, False

    async def skus(self, codes: set[str]) -> dict[str, UUID]:
        records = await self.session.scalars(
            select(SKU).where(SKU.tenant_id == self.tenant_id, SKU.code.in_(codes))
        )
        return {sku.code: sku.id for sku in records}

    async def zones(self) -> dict[str, UUID]:
        rows = await self.session.execute(
            select(Zone.code, Zone.id).where(
                Zone.tenant_id == self.tenant_id, Zone.warehouse_id == self.warehouse_id
            )
        )
        return {code: identifier for code, identifier in rows.tuples()}

    async def lock_stock(self, sku_ids: set[UUID]) -> list[tuple[Inventory, UUID]]:
        query = (
            select(Inventory, Location.zone_id)
            .join(
                Location,
                (Location.tenant_id == Inventory.tenant_id)
                & (Location.id == Inventory.location_id),
            )
            .where(
                Inventory.tenant_id == self.tenant_id,
                Location.warehouse_id == self.warehouse_id,
                Inventory.sku_id.in_(sku_ids),
            )
            .order_by(Inventory.id)
            .with_for_update(of=Inventory)
        )
        return [
            (row, zone) for row, zone in (await self.session.execute(query)).tuples()
        ]

    async def create_order(self, incoming: IncomingOrder) -> Order | None:
        statement = (
            insert(Order)
            .values(
                tenant_id=self.tenant_id,
                warehouse_id=self.warehouse_id,
                external_ref=incoming.external_ref,
                priority=incoming.priority,
                due_at=incoming.due_at,
            )
            .on_conflict_do_nothing(index_elements=["tenant_id", "external_ref"])
            .returning(Order)
        )
        return (await self.session.scalars(statement)).one_or_none()

    def add_line(
        self, order_id: UUID, sku_id: UUID, quantity: int, line_id: UUID
    ) -> None:
        self.session.add(
            OrderLine(
                id=line_id,
                tenant_id=self.tenant_id,
                warehouse_id=self.warehouse_id,
                order_id=order_id,
                sku_id=sku_id,
                quantity=quantity,
            )
        )

    def add_group(
        self, group_id: UUID, strategy: str, task_count: int, on_hold: bool = False
    ) -> None:
        self.session.add(
            PickGroup(
                id=group_id,
                tenant_id=self.tenant_id,
                warehouse_id=self.warehouse_id,
                strategy=strategy,
                task_count=task_count,
                on_hold=on_hold,
            )
        )

    def add_task(
        self,
        group_id: UUID,
        line_id: UUID,
        location_id: UUID,
        quantity: int,
        *,
        stock_id: UUID | None = None,
        sequence: int | None = None,
        tote: str | None = None,
    ) -> None:
        self.session.add(
            Task(
                tenant_id=self.tenant_id,
                warehouse_id=self.warehouse_id,
                pick_group_id=group_id,
                order_line_id=line_id,
                location_id=location_id,
                quantity=quantity,
                sequence=sequence,
                stock_id=stock_id,
                tote=tote,
            )
        )

    async def next_group(self) -> PickGroup | None:
        priority = (
            select(func.max(Order.priority))
            .select_from(Task)
            .join(
                OrderLine,
                (OrderLine.tenant_id == Task.tenant_id)
                & (OrderLine.warehouse_id == Task.warehouse_id)
                & (OrderLine.id == Task.order_line_id),
            )
            .join(
                Order,
                (Order.tenant_id == OrderLine.tenant_id)
                & (Order.warehouse_id == OrderLine.warehouse_id)
                & (Order.id == OrderLine.order_id),
            )
            .where(
                Task.tenant_id == PickGroup.tenant_id,
                Task.warehouse_id == PickGroup.warehouse_id,
                Task.pick_group_id == PickGroup.id,
            )
            .correlate(PickGroup)
            .scalar_subquery()
        )
        query = (
            select(PickGroup)
            .where(
                PickGroup.tenant_id == self.tenant_id,
                PickGroup.warehouse_id == self.warehouse_id,
                PickGroup.claimed_at.is_(None),
                PickGroup.on_hold.is_(False),
            )
            .order_by(
                func.coalesce(priority, 0).desc(), PickGroup.created_at, PickGroup.id
            )
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        return (await self.session.scalars(query)).one_or_none()

    async def lock_tasks(self, group_id: UUID) -> list[QueuedTask]:
        query = (
            select(Task, SKU.code, Location.code, Order.external_ref)
            .join(
                OrderLine,
                (OrderLine.tenant_id == Task.tenant_id)
                & (OrderLine.warehouse_id == Task.warehouse_id)
                & (OrderLine.id == Task.order_line_id),
            )
            .join(
                Order,
                (Order.tenant_id == OrderLine.tenant_id)
                & (Order.warehouse_id == OrderLine.warehouse_id)
                & (Order.id == OrderLine.order_id),
            )
            .join(
                SKU,
                (SKU.tenant_id == OrderLine.tenant_id) & (SKU.id == OrderLine.sku_id),
            )
            .join(
                Location,
                (Location.tenant_id == Task.tenant_id)
                & (Location.warehouse_id == Task.warehouse_id)
                & (Location.id == Task.location_id),
            )
            .where(
                Task.tenant_id == self.tenant_id,
                Task.warehouse_id == self.warehouse_id,
                Task.pick_group_id == group_id,
                Task.status == "queued",
                Task.worker_id.is_(None),
            )
            .order_by(Task.sequence.asc().nulls_last(), Task.id)
            .with_for_update(of=Task, skip_locked=True)
        )
        rows = await self.session.execute(query)
        return [
            QueuedTask(task, sku, location, ref)
            for task, sku, location, ref in rows.tuples()
        ]

    def claim(self, group: PickGroup, tasks: list[Task], worker_id: UUID) -> None:
        group.claimed_at = datetime.now(UTC)
        for task in tasks:
            task.worker_id = worker_id
            task.status = "assigned"
        self.audit(
            worker_id, "picking.claimed", "pick_group", group.id, {"tasks": len(tasks)}
        )

    def configure(
        self, warehouse: Warehouse, configuration: PickingConfiguration
    ) -> None:
        warehouse.picking_strategy = configuration.strategy
        rules = {
            k: v
            for k, v in warehouse.rules.items()
            if k not in PickingConfiguration.model_fields
        }
        rules.update(configuration.model_dump(exclude_none=True, exclude={"strategy"}))
        warehouse.rules = rules

    def audit(
        self,
        worker_id: UUID,
        action: str,
        kind: str,
        entity: UUID,
        details: dict[str, object],
    ) -> None:
        self.session.add(
            AuditLog(
                tenant_id=self.tenant_id,
                worker_id=worker_id,
                action=action,
                entity_type=kind,
                entity_id=entity,
                details=details,
            )
        )

    async def flush(self) -> None:
        await self.session.flush()
