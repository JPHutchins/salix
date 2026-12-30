from collections.abc import Sequence
from typing import NamedTuple

import rustworkx
from graphs import Node


class Moved(NamedTuple):
    graph: "rustworkx.PyDiGraph[Node, None]"
    numbers: dict[Node, int]


def moved(nodes: Sequence[Node]) -> Moved:
    graph: rustworkx.PyDiGraph[Node, None] = rustworkx.PyDiGraph()
    numbers = dict(zip(nodes, graph.add_nodes_from(nodes), strict=True))
    graph.add_edges_from_no_data(
        [(number, numbers[target]) for node, number in numbers.items() for target in node.edges]
    )

    return Moved(graph, numbers)


def reachable(moved: Moved, root: Node) -> frozenset[Node]:
    number = moved.numbers[root]

    return frozenset(
        map(moved.graph.__getitem__, (number, *rustworkx.descendants(moved.graph, number)))
    )


def reachable_count(moved: Moved, root: Node) -> int:
    return len(rustworkx.descendants(moved.graph, moved.numbers[root]))


def components(moved: Moved) -> list[list[Node]]:
    node_at = moved.graph.__getitem__

    return [
        [*map(node_at, group)] for group in rustworkx.strongly_connected_components(moved.graph)
    ]


def component_count(moved: Moved) -> int:
    return len(rustworkx.strongly_connected_components(moved.graph))


def dominators(moved: Moved, root: Node) -> dict[Node, Node]:
    node_at = moved.graph.__getitem__

    return {
        node_at(number): node_at(dominator)
        for number, dominator in rustworkx.immediate_dominators(
            moved.graph, moved.numbers[root]
        ).items()
    }


def topological(moved: Moved) -> list[Node]:
    try:
        return [*map(moved.graph.__getitem__, rustworkx.topological_sort(moved.graph))]
    except rustworkx.DAGHasCycle as error:
        raise ValueError("the graph has a cycle") from error
