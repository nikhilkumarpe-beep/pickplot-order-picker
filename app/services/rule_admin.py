from uuid import UUID

from app.repositories.picking import PickingRepository
from app.schemas.picking import IncomingLine
from app.schemas.rules import Actions, ItemProfile, PickRule, RuleBook
from app.services.errors import InvalidConfiguration
from app.services.picking import PickingService
from app.services.rules import read_book, resolve


class RuleAdmin:
    def __init__(self, repository: PickingRepository) -> None:
        self.repository = repository

    async def book(self) -> RuleBook:
        return read_book(await PickingService(self.repository).warehouse())

    async def add(self, rule: PickRule, worker: UUID) -> None:
        warehouse = await PickingService(self.repository).warehouse(lock=True)
        book = read_book(warehouse)
        if len(book.rules) >= 100:
            raise InvalidConfiguration("Remove a rule before adding another.")
        if any(previous.name == rule.name for previous in book.rules):
            raise InvalidConfiguration("A rule already uses this name.")
        if rule.then.zone and rule.then.zone not in await self.repository.zones():
            raise InvalidConfiguration(
                "The target zone does not exist in this warehouse."
            )
        if not rule.then.model_dump(exclude_none=True):
            raise InvalidConfiguration("Select at least one action.")
        if rule.when.sku and rule.when.sku not in await self.repository.skus(
            {rule.when.sku}
        ):
            raise InvalidConfiguration("Unknown SKU.")
        book.rules.append(rule)
        warehouse.rules = warehouse.rules | {"rule_book": book.model_dump(mode="json")}
        self.repository.audit(
            worker, "rules.created", "warehouse", warehouse.id, {"rule": rule.name}
        )

    async def delete(self, name: str, worker: UUID) -> None:
        warehouse = await PickingService(self.repository).warehouse(lock=True)
        book = read_book(warehouse)
        if not any(rule.name == name for rule in book.rules):
            raise InvalidConfiguration("Rule not found.")
        book.rules = [rule for rule in book.rules if rule.name != name]
        warehouse.rules = warehouse.rules | {"rule_book": book.model_dump(mode="json")}
        self.repository.audit(
            worker, "rules.deleted", "warehouse", warehouse.id, {"rule": name}
        )

    async def profile(self, sku: str, profile: ItemProfile, worker: UUID) -> None:
        warehouse = await PickingService(self.repository).warehouse(lock=True)
        book = read_book(warehouse)
        if sku not in await self.repository.skus({sku}):
            raise InvalidConfiguration("Unknown SKU.")
        if sku not in book.items and len(book.items) >= 1000:
            raise InvalidConfiguration(
                "This warehouse has reached the item-profile limit."
            )
        book.items[sku] = profile
        warehouse.rules = warehouse.rules | {"rule_book": book.model_dump(mode="json")}
        self.repository.audit(
            worker, "rules.item_profile_saved", "warehouse", warehouse.id, {"sku": sku}
        )

    async def preview(
        self, line: IncomingLine, draft: PickRule | None = None
    ) -> Actions:
        book = await self.book()
        if draft is not None:
            book.rules.append(draft)
        return resolve(book, line)
