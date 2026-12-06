from typing import Protocol

from app.schemas.picking import IncomingOrder
from app.services.errors import InvalidConfiguration


class PickingStrategy(Protocol):
    def groups(self, orders: list[IncomingOrder]) -> list[list[IncomingOrder]]: ...


class DiscretePicking:
    def groups(self, orders: list[IncomingOrder]) -> list[list[IncomingOrder]]:
        return [[order] for order in orders]


class BatchPicking:
    def __init__(self, max_orders: int, capacity: int | None) -> None:
        self.max_orders = max_orders
        self.capacity = capacity

    def groups(self, orders: list[IncomingOrder]) -> list[list[IncomingOrder]]:
        groups: list[list[IncomingOrder]] = []
        current: list[IncomingOrder] = []
        units = 0
        for order in orders:
            quantity = sum(line.quantity for line in order.lines)
            if self.capacity is not None and quantity > self.capacity:
                raise InvalidConfiguration(
                    f"Order {order.external_ref} exceeds the batch cart capacity."
                )
            over_capacity = (
                self.capacity is not None and units + quantity > self.capacity
            )
            if len(current) == self.max_orders or over_capacity:
                groups.append(current)
                current = []
                units = 0
            current.append(order)
            units += quantity
        if current:
            groups.append(current)
        return groups
