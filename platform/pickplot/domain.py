from collections import defaultdict
from heapq import heappop, heappush
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Code = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9-]{1,48}$")]
Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Segment(Model):
    alphabet: Literal["letters", "digits"]
    width: int = Field(ge=1, le=12)


class LocationFormat(Model):
    separator: Literal["-", ""]
    segments: list[Segment] = Field(min_length=1, max_length=6)

    def accepts(self, code: str) -> bool:
        if not self.separator:
            widths = [segment.width for segment in self.segments]
            if len(code) != sum(widths):
                return False
            chunks = []
            offset = 0
            for width in widths:
                chunks.append(code[offset : offset + width])
                offset += width
        else:
            chunks = code.split(self.separator)
        return len(chunks) == len(self.segments) and all(
            len(chunk) == segment.width
            and (chunk.isdigit() if segment.alphabet == "digits" else chunk.isalpha())
            for chunk, segment in zip(chunks, self.segments)
        )


class Edge(Model):
    source: Code
    target: Code
    cost: int = Field(gt=0, le=100_000)
    bidirectional: bool


class Rules(Model):
    return_to_start: bool
    max_stops: int = Field(ge=1, le=100)


class Warehouse(Model):
    name: Label
    location_format: LocationFormat
    locations: list[Code] = Field(min_length=1, max_length=1500)
    edges: list[Edge] = Field(max_length=8000)
    strategy: Literal["listed_order", "nearest_next"]
    rules: Rules

    @model_validator(mode="after")
    def check_layout(self) -> Self:
        locations = set(self.locations)
        if len(locations) != len(self.locations):
            raise ValueError("Location codes must be unique.")
        if not all(self.location_format.accepts(code) for code in locations):
            raise ValueError("Every location must match the configured format.")
        directions = set()
        for edge in self.edges:
            if (
                not {edge.source, edge.target} <= locations
                or edge.source == edge.target
            ):
                raise ValueError("Each edge must connect two configured locations.")
            pairs = [(edge.source, edge.target)]
            if edge.bidirectional:
                pairs.append((edge.target, edge.source))
            if any(pair in directions for pair in pairs):
                raise ValueError("Duplicate travel direction.")
            directions.update(pairs)
        return self


class RouteRequest(Model):
    start: Code
    stops: list[Code] = Field(min_length=1, max_length=100)


class RoutePlan(Model):
    path: list[Code]
    pick_order: list[Code]
    cost: int


def shortest_paths(
    edges: defaultdict[str, list[tuple[str, int]]], start: str
) -> tuple[dict[str, int], dict[str, str]]:
    distances = {start: 0}
    parents: dict[str, str] = {}
    queue = [(0, start)]
    while queue:
        cost, location = heappop(queue)
        if cost != distances[location]:
            continue
        for target, weight in edges[location]:
            distance = cost + weight
            if distance < distances.get(target, float("inf")):
                distances[target] = distance
                parents[target] = location
                heappush(queue, (distance, target))
    return distances, parents


def plan(config: Warehouse, request: RouteRequest) -> RoutePlan:
    if len(request.stops) > config.rules.max_stops:
        raise ValueError("This warehouse limits the number of stops per route.")
    if not {request.start, *request.stops} <= set(config.locations):
        raise ValueError("Start and stops must use configured location codes.")
    if len(set(request.stops)) != len(request.stops):
        raise ValueError("Pick stops must be distinct.")
    edges: defaultdict[str, list[tuple[str, int]]] = defaultdict(list)
    for edge in config.edges:
        edges[edge.source].append((edge.target, edge.cost))
        if edge.bidirectional:
            edges[edge.target].append((edge.source, edge.cost))
    remaining = list(request.stops)
    path = [request.start]
    visited = []
    total = 0
    while remaining or (config.rules.return_to_start and path[-1] != request.start):
        current = path[-1]
        distances, parents = shortest_paths(edges, current)
        if not remaining:
            target = request.start
        elif config.strategy == "nearest_next":
            target = min(
                remaining, key=lambda code: (distances.get(code, float("inf")), code)
            )
        else:
            target = remaining[0]
        if target not in distances:
            raise ValueError(f"No route from {current} to {target}.")
        if remaining:
            remaining.remove(target)
            visited.append(target)
        total += distances[target]
        leg = []
        location = target
        while location != current:
            leg.append(location)
            location = parents[location]
        path.extend(reversed(leg))
    return RoutePlan(path=path, pick_order=visited, cost=total)
