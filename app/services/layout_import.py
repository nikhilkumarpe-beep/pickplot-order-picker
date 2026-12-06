import csv
from io import StringIO

from pydantic import ValidationError

from app.schemas.graph import GraphLayout, LayoutImport
from app.services.errors import InvalidConfiguration

FIELDS = frozenset(
    {
        "type",
        "id",
        "x",
        "y",
        "floor",
        "location_code",
        "source",
        "target",
        "bidirectional",
        "kind",
        "cost",
        "label",
        "width",
        "height",
        "entry",
        "grid",
    }
)
ROW_FIELDS = {
    "layout": ("entry", "grid"),
    "node": ("id", "x", "y", "floor"),
    "edge": ("source", "target", "bidirectional", "kind", "cost"),
    "area": ("id", "kind", "label", "floor", "x", "y", "width", "height"),
}


def from_csv(content: str) -> GraphLayout:
    reader = csv.DictReader(
        StringIO(content.removeprefix("\ufeff"), newline=""), strict=True
    )
    fields = reader.fieldnames or []
    if "type" not in fields or set(fields) - FIELDS or len(fields) != len(set(fields)):
        raise InvalidConfiguration(
            "CSV needs a unique type column and recognized column names."
        )
    nodes: list[dict[str, object]] = []
    edges: list[dict[str, object]] = []
    areas: list[dict[str, object]] = []
    meta: dict[str, object] | None = None
    for row in reader:
        if (
            reader.line_num > 12_000
            or None in row
            or any(value is None for value in row.values())
        ):
            raise InvalidConfiguration(f"Invalid CSV row at line {reader.line_num}.")
        kind = row["type"].strip()
        required = ROW_FIELDS.get(kind)
        if required is None or any(not row.get(key, "").strip() for key in required):
            raise InvalidConfiguration(
                f"CSV line {reader.line_num} has an unknown type or missing fields."
            )
        optional = {"location_code"} if kind == "node" else set()
        if any(
            value.strip()
            for key, value in row.items()
            if key not in {"type", *required, *optional}
        ):
            raise InvalidConfiguration(
                f"CSV line {reader.line_num} contains fields for a different row type."
            )
        values: dict[str, object] = {key: row[key].strip() for key in required}
        if kind == "layout":
            if meta is not None:
                raise InvalidConfiguration("CSV may contain only one layout row.")
            meta = values
        elif kind == "node":
            values["location_code"] = row.get("location_code", "").strip() or None
            nodes.append(values)
        elif kind == "edge":
            direction = row["bidirectional"].strip().lower()
            if direction not in ("true", "false"):
                raise InvalidConfiguration(
                    f"CSV line {reader.line_num} needs true or false for bidirectional."
                )
            values["bidirectional"] = direction == "true"
            edges.append(values)
        else:
            areas.append(values)
    if meta is None:
        raise InvalidConfiguration(
            "CSV must contain a layout row with the entry and grid size."
        )
    return GraphLayout.model_validate(
        {**meta, "nodes": nodes, "edges": edges, "areas": areas}
    )


def parse_import(payload: LayoutImport) -> GraphLayout:
    try:
        if payload.format == "csv":
            return from_csv(payload.content)
        return GraphLayout.model_validate_json(payload.content)
    except csv.Error as error:
        raise InvalidConfiguration(f"Invalid CSV: {error}.") from None
    except ValidationError as error:
        first = error.errors(include_input=False)[0]
        location = ".".join(str(part) for part in first["loc"])
        raise InvalidConfiguration(
            f"Invalid layout at {location or 'document'}: {first['msg']}."
        ) from None
