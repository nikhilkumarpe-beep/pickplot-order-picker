import re
from collections.abc import Iterator
from dataclasses import dataclass

from app.schemas.graph import PatternPreview
from app.services.errors import InvalidConfiguration

_TOKEN = re.compile(
    r"(?P<literal>[A-Z0-9-]+)|\{(?P<field>zone|aisle|bay|level|L|D)(?::(?P<width>0?[1-9]|1[0-2]))?\}"
)
_ALPHA = "[A-Z]"
_ALNUM = "[A-Z0-9]"
_DIGIT = "[0-9]"


@dataclass(frozen=True)
class Part:
    field: str
    alphabet: str
    width: int | None


def parts(pattern: str) -> Iterator[str | Part]:
    offset = 0
    names = set()
    for match in _TOKEN.finditer(pattern):
        if offset != match.start():
            raise InvalidConfiguration("Invalid location pattern.")
        offset = match.end()
        if match["literal"]:
            yield match["literal"]
            continue
        field = match["field"]
        width = int(match["width"]) if match["width"] else None
        if field in ("L", "D"):
            if width is None:
                raise InvalidConfiguration(
                    "Legacy letter and digit fields need a width."
                )
            alphabet = _ALPHA if field == "L" else _DIGIT
        else:
            if field in names:
                raise InvalidConfiguration(
                    "A named location field can only appear once."
                )
            names.add(field)
            alphabet = _DIGIT if width or field in ("aisle", "bay") else _ALNUM
        yield Part(field, alphabet, width)
    if not pattern or offset != len(pattern):
        raise InvalidConfiguration("Invalid location pattern.")


def location_rule(pattern: str) -> re.Pattern[str]:
    tokens = []
    maximum = 0
    for token in parts(pattern):
        if isinstance(token, str):
            maximum += len(token)
            tokens.append(re.escape(token))
        else:
            maximum += token.width or 12
            repeat = f"{{{token.width}}}" if token.width else "{1,12}"
            tokens.append(token.alphabet + repeat)
    if maximum > 64:
        raise InvalidConfiguration(
            "Location pattern exceeds the 64-character code limit."
        )
    return re.compile("".join(tokens), re.ASCII)


def preview_code(preview: PatternPreview) -> str:
    rule = location_rule(preview.pattern)
    values = {
        "zone": preview.zone,
        "aisle": preview.aisle,
        "bay": preview.bay,
        "level": preview.level,
    }
    code = []
    for token in parts(preview.pattern):
        if isinstance(token, str):
            code.append(token)
            continue
        value = values.get(token.field)
        if value is None:
            value = ("A" if token.field == "L" else "0") * (token.width or 1)
        value = value.upper()
        if token.width and token.alphabet == _DIGIT and re.fullmatch(r"[0-9]+", value):
            value = value.zfill(token.width)
        if not re.fullmatch(
            token.alphabet + (f"{{{token.width}}}" if token.width else "{1,12}"), value
        ):
            raise InvalidConfiguration(
                f"Invalid value for location field {token.field}."
            )
        code.append(value)
    result = "".join(code)
    if not rule.fullmatch(result):
        raise InvalidConfiguration("The generated code does not match the pattern.")
    return result
