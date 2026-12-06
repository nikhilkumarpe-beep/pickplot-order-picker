import csv
import re
from collections import defaultdict
from io import StringIO

from pydantic import ValidationError

from app.schemas.picking import IncomingLine, IncomingOrder, IncomingOrders
from app.services.errors import InvalidConfiguration

MAX_UPLOAD = 1_000_000
CSV_COLUMNS = {"external_ref", "sku", "quantity"}


def parse_orders_csv(content: bytes) -> IncomingOrders:
    try:
        rows = csv.DictReader(
            StringIO(content.decode("utf-8-sig"), newline=""), strict=True
        )
        fields = rows.fieldnames or []
        if len(fields) != len(CSV_COLUMNS) or set(fields) != CSV_COLUMNS:
            raise InvalidConfiguration(
                "CSV requires external_ref, sku, and quantity columns."
            )
        orders: defaultdict[str, list[IncomingLine]] = defaultdict(list)
        for index, row in enumerate(rows, start=1):
            if index > 500:
                raise InvalidConfiguration(
                    "An ingestion request can contain at most 500 lines."
                )
            if None in row or any(value is None for value in row.values()):
                raise InvalidConfiguration(
                    f"CSV line {rows.line_num} has the wrong number of fields."
                )
            quantity = row["quantity"].strip()
            if not re.fullmatch(r"[0-9]{1,6}", quantity):
                raise InvalidConfiguration(
                    f"CSV line {rows.line_num} needs a positive whole-unit quantity."
                )
            orders[row["external_ref"].strip()].append(
                IncomingLine(sku=row["sku"], quantity=int(quantity))
            )
        return IncomingOrders(
            orders=[
                IncomingOrder(external_ref=ref, lines=lines)
                for ref, lines in orders.items()
            ]
        )
    except UnicodeError:
        raise InvalidConfiguration("CSV must use UTF-8 encoding.") from None
    except csv.Error:
        raise InvalidConfiguration("CSV quoting or row syntax is invalid.") from None
    except ValidationError as error:
        issue = error.errors(include_input=False)[0]
        raise InvalidConfiguration(f"Invalid order CSV: {issue['msg']}.") from None
