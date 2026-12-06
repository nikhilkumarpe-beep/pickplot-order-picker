import argparse
import random
from collections import defaultdict
from math import ceil
from statistics import mean, median
from time import perf_counter

from app.schemas.graph import GraphEdge, GraphLayout, GraphNode
from app.schemas.routing import Algorithm, RouteRequest
from app.services.route_solver import route
from app.services.routing_graph import compile_layout, precompute

ALGORITHMS: tuple[Algorithm, ...] = ("s_shape", "largest_gap", "ortools")


def warehouse(aisles: int, bays: int) -> GraphLayout:
    """Mixed-direction aisles with cross-aisles at both ends."""
    nodes = []
    edges = []
    for aisle in range(aisles):
        for bay in range(bays + 2):
            identifier = f"P{aisle}-{bay}"
            nodes.append(
                GraphNode(
                    id=identifier,
                    x=aisle * 12,
                    y=bay * 4,
                    floor=0,
                    location_code=f"L-{aisle:02d}-{bay:02d}"
                    if 0 < bay <= bays
                    else None,
                )
            )
            if bay:
                previous = f"P{aisle}-{bay - 1}"
                source, target = (
                    (previous, identifier) if aisle % 2 == 0 else (identifier, previous)
                )
                edges.append(
                    GraphEdge(
                        source=source,
                        target=target,
                        cost=4,
                        kind="aisle",
                        bidirectional=aisle % 3 == 2,
                    )
                )
            if aisle and bay in (0, bays + 1):
                edges.append(
                    GraphEdge(
                        source=f"P{aisle - 1}-{bay}",
                        target=identifier,
                        cost=12,
                        kind="aisle",
                        bidirectional=True,
                    )
                )
    return GraphLayout(grid=4, entry="P0-0", nodes=nodes, edges=edges, areas=[])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--orders", type=int, default=30)
    parser.add_argument("--lines", type=int, default=50)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    layout = compile_layout(warehouse(12, 14))
    if args.orders < 1 or not 1 <= args.lines <= len(layout.codes):
        parser.error(
            f"Orders must be positive and lines must be from 1 to {len(layout.codes)}."
        )
    started = perf_counter()
    matrix = precompute(layout)
    print(
        f"Matrix build: {(perf_counter() - started) * 1000:.2f} ms for {len(matrix.rows)} terminals."
    )
    rng = random.Random(args.seed)
    orders = [rng.sample(sorted(layout.codes), args.lines) for _ in range(args.orders)]
    timings: defaultdict[Algorithm, list[float]] = defaultdict(list)
    costs: defaultdict[Algorithm, list[float]] = defaultdict(list)
    fallbacks: defaultdict[Algorithm, int] = defaultdict(int)
    for sample in orders:
        for algorithm in ALGORITHMS:
            request = RouteRequest(locations=sample, algorithm=algorithm)
            started = perf_counter()
            result = route(layout, matrix, 0, request)
            timings[algorithm].append((perf_counter() - started) * 1000)
            costs[algorithm].append(result.cost)
            fallbacks[algorithm] += result.solver_used != algorithm
    print(
        f"{args.orders} warm-matrix orders, {args.lines} distinct pick locations per order, seed {args.seed}."
    )
    print(
        f"{'algorithm':<13}{'p50 ms':>9}{'p95 ms':>9}{'max ms':>9}{'mean cost':>12}{'fallbacks':>11}"
    )
    for algorithm in ALGORITHMS:
        values = sorted(timings[algorithm])
        p95 = values[ceil(len(values) * 0.95) - 1]
        print(
            f"{algorithm:<13}{median(values):>9.2f}{p95:>9.2f}{max(values):>9.2f}"
            f"{mean(costs[algorithm]):>12.2f}{fallbacks[algorithm]:>11}"
        )
    if args.lines == 50 and any(
        sorted(data)[ceil(len(data) * 0.95) - 1] >= 300 for data in timings.values()
    ):
        raise SystemExit("At least one algorithm missed the 300 ms p95 target.")


if __name__ == "__main__":
    main()
