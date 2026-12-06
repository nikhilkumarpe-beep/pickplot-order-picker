from collections.abc import Callable
from importlib import import_module
from typing import Protocol, cast

from app.schemas.routing import DistanceMatrix


class Duration(Protocol):
    def FromMilliseconds(self, milliseconds: int) -> None: ...


class SearchParameters(Protocol):
    first_solution_strategy: int
    local_search_metaheuristic: int
    time_limit: Duration


class IndexManager(Protocol):
    def IndexToNode(self, index: int) -> int: ...
    def NodeToIndex(self, node: int) -> int: ...


class Variable(Protocol):
    def RemoveValue(self, index: int) -> None: ...


class Assignment(Protocol):
    def Value(self, variable: Variable) -> int: ...


class Model(Protocol):
    def RegisterTransitCallback(self, callback: Callable[[int, int], int]) -> int: ...
    def SetArcCostEvaluatorOfAllVehicles(self, callback: int) -> None: ...
    def Size(self) -> int: ...
    def End(self, vehicle: int) -> int: ...
    def Start(self, vehicle: int) -> int: ...
    def NextVar(self, index: int) -> Variable: ...
    def CloseModelWithParameters(self, parameters: SearchParameters) -> None: ...
    def ReadAssignmentFromRoutes(
        self, routes: list[list[int]], ignore_inactive: bool
    ) -> Assignment | None: ...
    def SolveFromAssignmentWithParameters(
        self, initial: Assignment, parameters: SearchParameters
    ) -> Assignment | None: ...


class Bindings(Protocol):
    def RoutingIndexManager(
        self, count: int, vehicles: int, starts: list[int], ends: list[int]
    ) -> IndexManager: ...
    def RoutingModel(self, manager: IndexManager) -> Model: ...
    def DefaultRoutingSearchParameters(self) -> SearchParameters: ...


class FirstSolution(Protocol):
    PATH_CHEAPEST_ARC: int


class Metaheuristic(Protocol):
    GUIDED_LOCAL_SEARCH: int


class Enums(Protocol):
    FirstSolutionStrategy: FirstSolution
    LocalSearchMetaheuristic: Metaheuristic


bindings = cast(Bindings, import_module("ortools.constraint_solver.pywrapcp"))
enums = cast(Enums, import_module("ortools.constraint_solver.routing_enums_pb2"))


def optimize(
    matrix: DistanceMatrix,
    entry: str,
    stops: list[str],
    return_to_entry: bool,
) -> list[str] | None:
    if len(stops) < 2:
        return stops
    terminals = [entry, *stops]
    end = 0 if return_to_entry else len(terminals)
    if not return_to_entry:
        terminals.append("")  # Dummy endpoint for an open route.

    costs = [
        [0 if target == "" else matrix.distance(source, target) for target in terminals]
        for source in terminals
    ]
    integer_costs = [
        [
            0 if value is None or value == 0 else max(1, round(value * 1000))
            for value in row
        ]
        for row in costs
    ]

    manager = bindings.RoutingIndexManager(len(terminals), 1, [0], [end])
    model = bindings.RoutingModel(manager)

    def cost(source: int, target: int) -> int:
        return integer_costs[manager.IndexToNode(source)][manager.IndexToNode(target)]

    callback = model.RegisterTransitCallback(cost)
    model.SetArcCostEvaluatorOfAllVehicles(callback)
    indices = [*range(model.Size()), model.End(0)]
    node_for = {index: manager.IndexToNode(index) for index in indices}
    for source in range(model.Size()):
        variable = model.NextVar(source)
        for target in indices:
            if costs[node_for[source]][node_for[target]] is None:
                variable.RemoveValue(target)
    parameters = bindings.DefaultRoutingSearchParameters()
    parameters.first_solution_strategy = enums.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    parameters.local_search_metaheuristic = (
        enums.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    )
    parameters.time_limit.FromMilliseconds(100)
    model.CloseModelWithParameters(parameters)
    initial = model.ReadAssignmentFromRoutes(
        [[manager.NodeToIndex(node) for node in range(1, len(stops) + 1)]], False
    )
    if initial is None:
        return None
    solution = model.SolveFromAssignmentWithParameters(initial, parameters)
    if solution is None:
        return None
    order = []
    index = solution.Value(model.NextVar(model.Start(0)))
    while index != model.End(0):
        order.append(terminals[manager.IndexToNode(index)])
        index = solution.Value(model.NextVar(index))
    return order
