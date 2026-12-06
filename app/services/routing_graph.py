from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from functools import cmp_to_key

import networkx as nx

from app.schemas.graph import GraphLayout, GraphNode
from app.schemas.routing import AisleAxis, DistanceMatrix
from app.services.errors import InvalidConfiguration
from app.services.graph import graph


@dataclass(frozen=True)
class RoutingGraph:
    entry: str
    network: nx.DiGraph[str]
    points: dict[str, GraphNode]
    codes: dict[str, str]


def compile_layout(layout: GraphLayout) -> RoutingGraph:
    result = graph(layout)
    if result.report.errors:
        raise InvalidConfiguration(result.report.errors[0])
    return RoutingGraph(
        layout.entry,
        result.network,
        {point.id: point for point in layout.nodes if point.id in result.network},
        {
            point.location_code: point.id
            for point in layout.nodes
            if point.location_code is not None
        },
    )


def precompute(layout: RoutingGraph) -> DistanceMatrix:
    terminals = sorted({layout.entry, *layout.codes.values()})
    rows: dict[str, dict[str, float]] = {}
    for source in terminals:
        distance = nx.single_source_dijkstra_path_length(
            layout.network, source, weight="weight"
        )
        rows[source] = {
            target: float(distance[target])
            for target in terminals
            if target in distance
        }
    return DistanceMatrix(rows=rows)


def aisle_key(point: GraphNode, axis: AisleAxis) -> tuple[int, int]:
    return point.floor, point.x if axis == "x" else point.y


def along(point: GraphNode, axis: AisleAxis) -> int:
    return point.y if axis == "x" else point.x


def aisle_groups(
    layout: RoutingGraph,
    stops: list[str],
    axis: AisleAxis,
) -> list[tuple[tuple[int, int], list[str]]]:
    entry = layout.points[layout.entry]
    groups: defaultdict[tuple[int, int], list[str]] = defaultdict(list)
    for stop in stops:
        groups[aisle_key(layout.points[stop], axis)].append(stop)
    ordered = sorted(
        groups, key=lambda key: (abs(key[0] - entry.floor), key[0], key[1])
    )
    return [
        (
            key,
            sorted(
                groups[key], key=lambda stop: (along(layout.points[stop], axis), stop)
            ),
        )
        for key in ordered
    ]


def one_way_aisles(layout: RoutingGraph, axis: AisleAxis) -> dict[tuple[int, int], int]:
    directions: defaultdict[tuple[int, int], set[int]] = defaultdict(set)
    for source, target in layout.network.edges:
        a, b = layout.points[source], layout.points[target]
        key = aisle_key(a, axis)
        delta = along(b, axis) - along(a, axis)
        if key == aisle_key(b, axis) and delta:
            directions[key].add(1 if delta > 0 else -1)
    return {
        key: next(iter(signs)) for key, signs in directions.items() if len(signs) == 1
    }


def s_shape(layout: RoutingGraph, stops: list[str], axis: AisleAxis) -> list[str]:
    forced = one_way_aisles(layout, axis)
    ordered: list[str] = []
    direction = 1
    for key, aisle in aisle_groups(layout, stops, axis):
        direction = forced.get(key, direction)
        ordered.extend(aisle if direction == 1 else reversed(aisle))
        direction *= -1
    return ordered


def largest_gap(layout: RoutingGraph, stops: list[str], axis: AisleAxis) -> list[str]:
    forced = one_way_aisles(layout, axis)
    aisle_coordinates: defaultdict[tuple[int, int], list[int]] = defaultdict(list)
    for point in layout.points.values():
        aisle_coordinates[aisle_key(point, axis)].append(along(point, axis))
    ordered: list[str] = []
    for key, aisle in aisle_groups(layout, stops, axis):
        if key in forced:
            ordered.extend(aisle if forced[key] == 1 else reversed(aisle))
            continue
        limits = aisle_coordinates[key]
        positions = [
            min(limits),
            *(along(layout.points[stop], axis) for stop in aisle),
            max(limits),
        ]
        split = max(
            range(len(positions) - 1),
            key=lambda index: positions[index + 1] - positions[index],
        )
        ordered.extend(aisle[:split])
        ordered.extend(reversed(aisle[split:]))
    return ordered


def directed_order(matrix: DistanceMatrix, preference: list[str]) -> list[str]:
    """Honor forced precedence between strongly connected regions."""
    rank = {node: index for index, node in enumerate(preference)}
    for index, source in enumerate(preference):
        for target in preference[index + 1 :]:
            if (
                matrix.distance(source, target) is None
                and matrix.distance(target, source) is None
            ):
                raise InvalidConfiguration(
                    "One-way connections separate pick stops into incompatible branches."
                )

    def compare(a: str, b: str) -> int:
        if matrix.distance(a, b) is None:
            return 1
        if matrix.distance(b, a) is None:
            return -1
        return rank[a] - rank[b]

    return sorted(preference, key=cmp_to_key(compare))
