import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import cast
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.models import Inventory, Warehouse
from app.repositories.picking import PickingRepository
from app.schemas.picking import (
    Claim,
    ClaimedTask,
    IncomingOrders,
    IngestionResult,
    PickingConfiguration,
    StrategyName,
)
from app.schemas.rules import ItemProfile
from app.services.errors import Conflict, InvalidConfiguration, MissingResource
from app.services.rules import check_tote, order_policy, read_book, resolve
from app.services.strategies import BatchPicking, DiscretePicking, PickingStrategy


@dataclass(frozen=True)
class Allocation:
    line_id: UUID
    location_id: UUID
    stock_id: UUID
    quantity: int
    zone: UUID
    order_ref: str
    item: ItemProfile


def warehouse_configuration(warehouse: Warehouse) -> PickingConfiguration:
    try:
        config = {
            key: value
            for key, value in warehouse.rules.items()
            if key in PickingConfiguration.model_fields and key != "strategy"
        }
        return PickingConfiguration.model_validate(
            config | {"strategy": warehouse.picking_strategy}
        )
    except ValidationError:
        raise InvalidConfiguration(
            "Warehouse picking configuration is invalid."
        ) from None


def strategy_for(config: PickingConfiguration) -> PickingStrategy:
    if config.strategy in ("discrete", "zone"):
        return DiscretePicking()
    return BatchPicking(config.max_orders_per_batch or 200, config.cart_capacity_units)


def reserve(
    stock: list[tuple[Inventory, UUID]],
    line_id: UUID,
    quantity: int,
    code: str,
    required_zone: UUID | None,
    order_ref: str,
    item: ItemProfile,
) -> list[Allocation]:
    allocations = []
    missing = quantity
    for row, zone in stock:
        if required_zone is not None and zone != required_zone:
            continue
        take = min(missing, row.on_hand - row.reserved)
        if take:
            row.reserved += take
            allocations.append(
                Allocation(
                    line_id, row.location_id, row.id, take, zone, order_ref, item
                )
            )
            missing -= take
        if not missing:
            break
    if missing:
        where = " in the required zone" if required_zone is not None else ""
        raise Conflict(
            f"Insufficient available stock for SKU {code}{where}. Missing {missing} units."
        )
    return allocations


class PickingService:
    def __init__(self, repository: PickingRepository) -> None:
        self.repository = repository

    async def warehouse(self, *, lock: bool = False) -> Warehouse:
        row = await self.repository.warehouse(lock=lock)
        if row is None:
            raise MissingResource("Warehouse not found.")
        return row

    async def configure(
        self, values: PickingConfiguration, worker_id: UUID
    ) -> PickingConfiguration:
        row = await self.warehouse(lock=True)
        self.repository.configure(row, values)
        self.repository.audit(
            worker_id,
            "picking.configured",
            "warehouse",
            row.id,
            {"strategy": values.strategy},
        )
        return values

    async def ingest(
        self, payload: IncomingOrders, key: str, worker_id: UUID
    ) -> IngestionResult:
        warehouse = await self.warehouse()
        checksum = sha256(
            json.dumps(
                payload.model_dump(mode="json", exclude_defaults=True),
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        receipt, created = await self.repository.start_receipt(key, checksum)
        if not created:
            if receipt.request_hash != checksum:
                raise Conflict(
                    "This idempotency key was already used with a different payload."
                )
            if receipt.result is None:
                raise Conflict("This idempotency key has no completed result.")
            return IngestionResult.model_validate(receipt.result)

        configuration = warehouse_configuration(warehouse)
        planned = strategy_for(configuration).groups(payload.orders)
        maximum = warehouse.rules.get("max_order_lines")
        if (
            type(maximum) is int
            and maximum > 0
            and any(len(order.lines) > maximum for order in payload.orders)
        ):
            raise InvalidConfiguration(
                f"This warehouse permits at most {maximum} lines per order."
            )

        codes = {line.sku for order in payload.orders for line in order.lines}
        skus = await self.repository.skus(codes)
        unknown = sorted(codes - skus.keys())
        if unknown:
            raise InvalidConfiguration("Unknown SKU: " + unknown[0])
        book = read_book(warehouse)
        zones = await self.repository.zones()
        stock: defaultdict[UUID, list[tuple[Inventory, UUID]]] = defaultdict(list)
        for row, zone in await self.repository.lock_stock(set(skus.values())):
            if row.expires_on is not None and row.expires_on < datetime.now(UTC).date():
                continue
            stock[row.sku_id].append((row, zone))
        now = datetime.now(UTC)
        for rows in stock.values():
            if configuration.rotation == "fefo":
                rows.sort(
                    key=lambda entry: (
                        entry[0].expires_on is None,
                        entry[0].expires_on,
                        entry[0].received_at,
                        entry[0].id,
                    )
                )
            else:
                rows.sort(key=lambda entry: (entry[0].received_at, entry[0].id))

        allocated: dict[str, list[Allocation]] = {}
        order_ids = []
        for incoming in sorted(payload.orders, key=lambda order: order.external_ref):
            check_tote(incoming, book, configuration)
            actions = [resolve(book, line) for line in incoming.lines]
            order = await self.repository.create_order(
                order_policy(incoming, actions, now)
            )
            if order is None:
                raise Conflict(
                    f"Order reference {incoming.external_ref} already exists."
                )
            order_ids.append(order.id)
            parts = []
            for line, action in zip(incoming.lines, actions, strict=True):
                sku_id, line_id = skus[line.sku], uuid4()
                if action.zone is not None and action.zone not in zones:
                    raise InvalidConfiguration(
                        f"Picking rule references an unknown zone {action.zone}."
                    )
                parts.extend(
                    reserve(
                        stock[sku_id],
                        line_id,
                        line.quantity,
                        line.sku,
                        zones[action.zone] if action.zone is not None else None,
                        incoming.external_ref,
                        book.items.get(line.sku, ItemProfile()),
                    )
                )
                self.repository.add_line(order.id, sku_id, line.quantity, line_id)
            allocated[incoming.external_ref] = parts
        await self.repository.flush()

        group_ids = []
        task_count = 0
        for orders in planned:
            allocations = [
                part for order in orders for part in allocated[order.external_ref]
            ]
            partitions: defaultdict[UUID | None, list[Allocation]] = defaultdict(list)
            for part in allocations:
                partitions[
                    part.zone if configuration.strategy == "zone" else None
                ].append(part)
            for picks in partitions.values():
                group_id = uuid4()
                self.repository.add_group(
                    group_id,
                    configuration.strategy,
                    len(picks),
                    configuration.manual_release or configuration.strategy == "wave",
                )
                if configuration.sequence_weight_fragile:
                    picks.sort(
                        key=lambda part: (part.item.fragile, -(part.item.weight_g or 0))
                    )
                for index, part in enumerate(picks):
                    self.repository.add_task(
                        group_id,
                        part.line_id,
                        part.location_id,
                        part.quantity,
                        stock_id=part.stock_id,
                        sequence=index
                        if configuration.sequence_weight_fragile
                        else None,
                        tote=part.order_ref
                        if configuration.strategy == "cluster"
                        else None,
                    )
                group_ids.append(group_id)
                task_count += len(picks)
        result = IngestionResult(
            order_ids=order_ids, group_ids=group_ids, task_count=task_count
        )
        receipt.result = result.model_dump(mode="json")
        self.repository.audit(
            worker_id,
            "orders.ingested",
            "warehouse",
            warehouse.id,
            {
                "orders": len(order_ids),
                "groups": len(group_ids),
                "tasks": task_count,
            },
        )
        return result

    async def claim(self, worker_id: UUID) -> Claim | None:
        await self.warehouse()
        group = await self.repository.next_group()
        if group is None:
            return None
        tasks = await self.repository.lock_tasks(group.id)
        if len(tasks) != group.task_count:
            raise Conflict(
                "This pick group could not be claimed in full. Retry the request."
            )
        strategy = cast(StrategyName, group.strategy)
        self.repository.claim(group, [task.row for task in tasks], worker_id)
        return Claim(
            group_id=group.id,
            strategy=strategy,
            tasks=[
                ClaimedTask(
                    id=task.row.id,
                    order_line_id=task.row.order_line_id,
                    location_id=task.row.location_id,
                    quantity=task.row.quantity,
                    sku=task.sku,
                    location_code=task.location_code,
                    order_ref=task.order_ref,
                    sequence=task.row.sequence,
                    tote=task.row.tote,
                )
                for task in tasks
            ],
        )
