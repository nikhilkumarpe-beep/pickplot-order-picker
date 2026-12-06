from itertools import pairwise
from typing import cast

import networkx as nx

from app.schemas.routing import (
    Algorithm,
    DistanceMatrix,
    RouteLeg,
    RouteRequest,
    RouteResult,
)
from app.services.errors import InvalidConfiguration
from app.services.optimizer import optimize
from app.services.routing_graph import (
    RoutingGraph,
    directed_order,
    largest_gap,
    s_shape,
)


def route(
    layout: RoutingGraph, matrix: DistanceMatrix, revision: int, request: RouteRequest
) -> RouteResult:
    unique = list(dict.fromkeys(request.locations))
    unknown = [code for code in unique if code not in layout.codes]
    if unknown:
        raise InvalidConfiguration(
            f"Pick location {unknown[0]} is not mapped in the layout."
        )
    by_node = {layout.codes[code]: code for code in unique}
    stops = [node for node in by_node if node != layout.entry]
    if request.return_to_entry:
        for node in stops:
            if matrix.distance(node, layout.entry) is None:
                raise InvalidConfiguration(
                    f"Pick location {by_node[node]} has no permitted return path to the entry."
                )

    preferences = {
        "s_shape": s_shape,
        "largest_gap": largest_gap,
    }

    def total(order: list[str]) -> float:
        itinerary = [layout.entry, *order]
        if order and request.return_to_entry:
            itinerary.append(layout.entry)
        return sum(matrix.distance(a, b) or 0.0 for a, b in pairwise(itinerary))

    actual: Algorithm = request.algorithm
    if request.algorithm == "ortools":
        snake = directed_order(matrix, s_shape(layout, stops, request.aisle_axis))
        gap = directed_order(matrix, largest_gap(layout, stops, request.aisle_axis))
        if total(gap) < total(snake):
            starting_method: Algorithm = "largest_gap"
            ordered = gap
        else:
            starting_method = "s_shape"
            ordered = snake
        solution = optimize(matrix, layout.entry, ordered, request.return_to_entry)
        if solution is not None and total(solution) <= total(ordered):
            ordered = solution
        else:
            actual = starting_method
    else:
        ordered = directed_order(
            matrix, preferences[request.algorithm](layout, stops, request.aisle_axis)
        )
    picks = ([by_node[layout.entry]] if layout.entry in by_node else []) + [
        by_node[node] for node in ordered
    ]
    itinerary = [layout.entry, *ordered]
    if ordered and request.return_to_entry:
        itinerary.append(layout.entry)
    return assemble(
        layout, matrix, revision, request.algorithm, actual, picks, itinerary
    )


def ordered_route(
    layout: RoutingGraph, matrix: DistanceMatrix, revision: int, locations: list[str]
) -> RouteResult:
    if any(code not in layout.codes for code in locations):
        raise InvalidConfiguration("A sequenced pick location is not mapped.")
    points = [layout.entry, *(layout.codes[code] for code in locations)]
    itinerary = [
        node
        for index, node in enumerate(points)
        if index == 0 or node != points[index - 1]
    ]
    return assemble(
        layout, matrix, revision, "s_shape", "s_shape", locations, itinerary
    )


def assemble(
    layout: RoutingGraph,
    matrix: DistanceMatrix,
    revision: int,
    algorithm: Algorithm,
    actual: Algorithm,
    picks: list[str],
    itinerary: list[str],
) -> RouteResult:
    path = [layout.entry]
    legs = []
    for start, end in pairwise(itinerary):
        distance = matrix.distance(start, end)
        if distance is None:
            raise InvalidConfiguration(f"No directed path from {start} to {end}.")
        nodes = cast(
            list[str], nx.shortest_path(layout.network, start, end, weight="weight")
        )
        legs.append(RouteLeg(start=start, end=end, nodes=nodes, cost=distance))
        path.extend(nodes[1:])
    return RouteResult(
        layout_revision=revision,
        algorithm=algorithm,
        solver_used=actual,
        pick_order=picks,
        path=path,
        legs=legs,
        cost=sum(leg.cost for leg in legs),
    )
