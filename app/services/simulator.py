from collections import Counter, defaultdict
from collections.abc import Callable, Generator
from dataclasses import dataclass
from itertools import pairwise
from math import sqrt

from simpy import Environment, PriorityResource
from simpy.events import Event

from app.schemas.graph import GraphLayout
from app.schemas.routing import RouteRequest
from app.schemas.simulation import (
    ReplayOrder,
    ReplayStop,
    Scenario,
    SimulationMetrics,
    SimulationRequest,
)
from app.services.errors import InvalidConfiguration
from app.services.route_solver import route
from app.services.routing_graph import compile_layout, precompute

DAY = 86_400


@dataclass(frozen=True)
class Work:
    available: float
    priority: int
    stops: list[tuple[str, ReplayStop]]


def work_orders(orders: list[ReplayOrder], scenario: Scenario) -> list[Work]:
    if scenario.strategy == "discrete":
        return [
            Work(
                order.arrival_seconds,
                order.priority,
                [(order.ref, stop) for stop in order.stops],
            )
            for order in orders
        ]
    if scenario.strategy == "zone":
        work: list[Work] = []
        for order in orders:
            zones: defaultdict[str, list[tuple[str, ReplayStop]]] = defaultdict(list)
            for stop in order.stops:
                zones[stop.zone].append((order.ref, stop))
            work.extend(
                Work(order.arrival_seconds, order.priority, stops)
                for stops in zones.values()
            )
        return work

    release_seconds = (
        scenario.release_seconds
        if scenario.strategy == "wave"
        else min(scenario.release_seconds, 60)
    )
    windows: defaultdict[float, list[ReplayOrder]] = defaultdict(list)
    for order in orders:
        release = (
            (int(order.arrival_seconds) // release_seconds + 1) * release_seconds
            if release_seconds
            else order.arrival_seconds
        )
        windows[release].append(order)
    result = []
    for ready, members in sorted(windows.items()):
        ranked = sorted(
            members,
            key=lambda order: (-order.priority, order.arrival_seconds, order.ref),
        )
        size = scenario.max_orders_per_group
        for start in range(0, len(ranked), size):
            group = ranked[start : start + size]
            result.append(
                Work(
                    ready,
                    max(order.priority for order in group),
                    [(order.ref, stop) for order in group for stop in order.stops],
                )
            )
    return result


def run_comparison(
    graph: GraphLayout,
    revision: int,
    orders: list[ReplayOrder],
    request: SimulationRequest,
) -> list[SimulationMetrics]:
    layout = compile_layout(graph)
    matrix = precompute(layout)
    profile_cache: dict[tuple[str, ...], tuple[float, list[tuple[str, float]]]] = {}

    def profile(codes: tuple[str, ...]) -> tuple[float, list[tuple[str, float]]]:
        saved = profile_cache.get(codes)
        if saved is not None:
            return saved
        result = route(
            layout,
            matrix,
            revision,
            RouteRequest(locations=list(codes), algorithm="s_shape"),
        )
        # Leg boundaries prevent a pass-through from being counted as a pick.
        boundaries: dict[str, float] = {layout.entry: 0}
        distance = 0.0
        for leg in result.legs:
            for first, second in pairwise(leg.nodes):
                a, b = layout.points[first], layout.points[second]
                distance += sqrt(
                    ((a.x - b.x) * request.meters_per_coordinate) ** 2
                    + ((a.y - b.y) * request.meters_per_coordinate) ** 2
                    + ((a.floor - b.floor) * request.meters_per_floor) ** 2
                )
            boundaries.setdefault(leg.end, distance)
        answer = (
            distance,
            [(code, boundaries[layout.codes[code]]) for code in result.pick_order],
        )
        profile_cache[codes] = answer
        return answer

    return [measure(orders, scenario, profile) for scenario in request.scenarios]


def measure(
    orders: list[ReplayOrder],
    scenario: Scenario,
    profile: Callable[[tuple[str, ...]], tuple[float, list[tuple[str, float]]]],
) -> SimulationMetrics:
    env = Environment()
    pool = PriorityResource(env, capacity=scenario.pickers)
    order_remaining = Counter(order.ref for order in orders for _ in order.stops)
    line_remaining = Counter(stop.line for order in orders for stop in order.stops)
    order_done: dict[str, float] = {}
    line_done: set[str] = set()
    traveled = 0.0

    def process(work: Work) -> Generator[Event, object, None]:
        nonlocal traveled
        yield env.timeout(work.available)
        with pool.request(priority=-work.priority) as worker:
            yield worker
            by_location: defaultdict[str, list[tuple[str, ReplayStop]]] = defaultdict(
                list
            )
            for ref, stop in work.stops:
                by_location[stop.location].append((ref, stop))
            if len(by_location) > 200:
                raise InvalidConfiguration(
                    "A simulated group exceeds 200 distinct locations. Reduce group size."
                )
            if scenario.strategy == "cluster":
                yield env.timeout(
                    len({ref for ref, _ in work.stops}) * scenario.tote_setup_seconds
                )
            distance, stops = profile(tuple(sorted(by_location)))
            previous = 0.0
            for location, at in stops:
                leg = at - previous
                if leg:
                    traveled += min(
                        leg, (DAY - float(env.now)) * scenario.meters_per_second
                    )
                    yield env.timeout(leg / scenario.meters_per_second)
                previous = at
                for ref, stop in by_location[location]:
                    yield env.timeout(scenario.pick_seconds)
                    order_remaining[ref] -= 1
                    line_remaining[stop.line] -= 1
                    if order_remaining[ref] == 0:
                        order_done[ref] = float(env.now)
                    if line_remaining[stop.line] == 0:
                        line_done.add(stop.line)
            remainder = distance - previous
            if remainder > 0:
                traveled += min(
                    remainder, (DAY - float(env.now)) * scenario.meters_per_second
                )
                yield env.timeout(remainder / scenario.meters_per_second)

    for work in sorted(
        work_orders(orders, scenario),
        key=lambda item: (item.available, -item.priority),
    ):
        if work.available < DAY:
            env.process(process(work))
    env.run(until=DAY)
    eligible = [
        order
        for order in orders
        if order.due_seconds is not None and order.due_seconds <= DAY
    ]
    misses = sum(
        order.due_seconds is not None
        and order_done.get(order.ref, float("inf")) > order.due_seconds
        for order in eligible
    )
    return SimulationMetrics(
        label=scenario.label,
        strategy=scenario.strategy,
        pickers=scenario.pickers,
        orders_completed=len(order_done),
        lines_completed=len(line_done),
        orders_per_hour=round(len(order_done) / 24, 2),
        distance_m=round(traveled, 2),
        sla_misses=misses,
        sla_eligible_orders=len(eligible),
        unfinished_orders=len(orders) - len(order_done),
    )
