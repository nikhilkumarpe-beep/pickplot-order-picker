from datetime import UTC, datetime, timedelta

from app.models import Warehouse
from app.schemas.picking import IncomingLine, IncomingOrder, PickingConfiguration
from app.schemas.rules import Actions, ItemProfile, RuleBook
from app.services.errors import InvalidConfiguration


def read_book(warehouse: Warehouse) -> RuleBook:
    return RuleBook.model_validate(warehouse.rules.get("rule_book", {}))


def resolve(book: RuleBook, line: IncomingLine) -> Actions:
    profile = book.items.get(line.sku, ItemProfile())
    result: dict[str, object] = {}
    for rule in book.rules:
        tests = rule.when
        if (
            (tests.sku is None or line.sku == tests.sku)
            and (tests.hazmat is None or profile.hazmat == tests.hazmat)
            and (tests.fragile is None or profile.fragile == tests.fragile)
            and (tests.minimum_units is None or line.quantity >= tests.minimum_units)
        ):
            for field, value in rule.then.model_dump(exclude_none=True).items():
                result.setdefault(field, value)
    return Actions.model_validate(result)


def order_policy(
    order: IncomingOrder, policies: list[Actions], now: datetime
) -> IncomingOrder:
    due = order.due_at
    if any(policy.deadline == "same_day" for policy in policies):
        deadline = datetime.combine(
            now.date() + timedelta(days=1), datetime.min.time(), UTC
        ) - timedelta(seconds=1)
        due = min(due, deadline) if due else deadline
    return order.model_copy(
        update={
            "due_at": due,
            "priority": max(
                order.priority, *(policy.priority or 0 for policy in policies)
            ),
        }
    )


def check_tote(
    order: IncomingOrder, book: RuleBook, config: PickingConfiguration
) -> None:
    grams = cube = 0
    for line in order.lines:
        item = book.items.get(line.sku, ItemProfile())
        if (config.tote_weight_g is not None and item.weight_g is None) or (
            config.tote_cube_cm3 is not None and item.cube_cm3 is None
        ):
            raise InvalidConfiguration(
                f"Missing tote dimensions or weight for SKU {line.sku}."
            )
        grams += (item.weight_g or 0) * line.quantity
        cube += (item.cube_cm3 or 0) * line.quantity
    if (config.tote_weight_g is not None and grams > config.tote_weight_g) or (
        config.tote_cube_cm3 is not None and cube > config.tote_cube_cm3
    ):
        raise InvalidConfiguration(
            f"Order {order.external_ref} exceeds the configured tote limits."
        )
