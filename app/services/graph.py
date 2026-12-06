from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import networkx as nx

from app.schemas.graph import Area, GraphLayout, GraphNode, LayoutReport


@dataclass(frozen=True)
class GraphResult:
    network: nx.DiGraph[str]
    report: LayoutReport


def intersects(source: GraphNode, target: GraphNode, area: Area) -> bool:
    """Intersect a closed rectangle with a segment using parametric clipping."""
    start, end = 0.0, 1.0
    for origin, delta, low, high in (
        (source.x, target.x - source.x, area.x, area.x + area.width),
        (source.y, target.y - source.y, area.y, area.y + area.height),
    ):
        if delta == 0:
            if not low <= origin <= high:
                return False
            continue
        near, far = sorted(((low - origin) / delta, (high - origin) / delta))
        start, end = max(start, near), min(end, far)
        if start > end:
            return False
    return True


def graph(layout: GraphLayout) -> GraphResult:
    network: nx.DiGraph[str] = nx.DiGraph()
    errors: list[str] = []
    blocked_edges: list[str] = []
    nodes = {node.id: node for node in layout.nodes}
    locations = [node.location_code for node in layout.nodes if node.location_code]
    if len(nodes) != len(layout.nodes):
        errors.append("Node IDs must be unique.")
    if len(set(locations)) != len(locations):
        errors.append("Location codes may only appear on one node.")
    if len({area.id for area in layout.areas}) != len(layout.areas):
        errors.append("Area IDs must be unique.")

    blocks: dict[int, list[Area]] = defaultdict(list)
    for area in layout.areas:
        if area.kind == "blocked":
            blocks[area.floor].append(area)
    blocked_nodes = {
        node.id
        for node in nodes.values()
        if any(intersects(node, node, area) for area in blocks[node.floor])
    }
    network.add_nodes_from(node for node in nodes if node not in blocked_nodes)
    directions = set()
    for edge in layout.edges:
        label = f"{edge.source} → {edge.target}"
        source, target = nodes.get(edge.source), nodes.get(edge.target)
        if source is None or target is None or source.id == target.id:
            errors.append(f"{label} needs two distinct known nodes.")
            continue
        vertical = source.floor != target.floor
        if vertical != (edge.kind != "aisle") or (
            vertical and (source.x, source.y) != (target.x, target.y)
        ):
            errors.append(
                f"{label} needs a same-floor aisle or aligned stairs/lift between floors."
            )
            continue
        pairs = [(source.id, target.id)]
        if edge.bidirectional:
            pairs.append((target.id, source.id))
        if any(pair in directions for pair in pairs):
            errors.append(f"{label} duplicates a travel direction.")
            continue
        directions.update(pairs)
        if (
            source.id in blocked_nodes
            or target.id in blocked_nodes
            or (
                not vertical
                and any(
                    intersects(source, target, area) for area in blocks[source.floor]
                )
            )
        ):
            blocked_edges.append(label)
            continue
        for a, b in pairs:
            network.add_edge(a, b, weight=edge.cost, kind=edge.kind)

    reachable: set[str] = set()
    if layout.entry not in network:
        errors.append("Entry must be a known, unblocked node.")
    else:
        reachable = nx.descendants(network, layout.entry) | {layout.entry}
    for node in nodes.values():
        if node.location_code and node.id not in reachable:
            errors.append(
                f"Location {node.location_code} is unreachable from the entry."
            )
    dead_ends = sorted(
        node
        for node in reachable
        if node != layout.entry
        and (
            network.out_degree(node) == 0
            or len(set(network.predecessors(node)) | set(network.successors(node))) <= 1
        )
    )
    return GraphResult(
        network,
        LayoutReport(errors=errors, dead_ends=dead_ends, blocked_edges=blocked_edges),
    )
