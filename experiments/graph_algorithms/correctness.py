import random
import sys
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from ctypes import CDLL
from importlib.util import find_spec
from pathlib import Path
from typing import NamedTuple, TypeVar

import graph_algorithms as c
import loops
from graphs import (
    Graph,
    Links,
    Node,
    acyclic_links,
    linked_nodes,
    name_of,
    named_nodes,
    random_links,
)

import salix

N = TypeVar("N", bound=Hashable)
RUSTWORKX = find_spec("rustworkx") is not None


class Case(NamedTuple):
    links: Links
    roots: tuple[int, ...]


def main(build: str, count: int, large: int) -> None:
    assert all(str(module.__file__).startswith(build) for module in (salix, c)), (
        salix.__file__,
        c.__file__,
    )
    cases = [*map(small_case, range(count)), *map(large_case, range(large))]
    for case in cases:
        check_nodes(case)
        check_names(case)
        check_equal_names(case)
        if RUSTWORKX:
            check_rustworkx(case)
    print(
        sys.version.split(" (")[0],
        f"{count} small graphs and {large} with 3,000 nodes",
        f"{sum(map(is_cyclic, cases))} with a cycle",
        f"{sum(any(n in edges for n, edges in enumerate(case.links)) for case in cases)} with a self-loop",
        f"{sum(any(len({*edges}) < len(edges) for edges in case.links) for case in cases)} with a repeated edge",
        f"{sum(len(reached(case.links, case.roots)) < len(case.links) for case in cases)} with an unreachable part",
        "with rustworkx" if RUSTWORKX else "without rustworkx",
        "ok",
        sep=", ",
    )


def small_case(seed: int) -> Case:
    source = random.Random(seed)
    size = source.randrange(1, 25)
    acyclic = source.random() < 0.4
    density = source.choice((1.0, 2.0, 3.0))

    return Case(
        tuple(
            tuple(
                source.randrange(number + 1, size) if acyclic else source.randrange(size)
                for _ in range(min(6, int(source.expovariate(1 / density))))
                if not acyclic or number + 1 < size
            )
            for number in range(size)
        ),
        tuple(source.randrange(size) for _ in range(source.randrange(1, 4))),
    )


def large_case(seed: int) -> Case:
    return Case(acyclic_links(3000, seed) if seed % 2 else random_links(3000, seed), (0,))


def check_nodes(case: Case) -> None:
    graph = linked_nodes(case.links)
    roots = tuple(graph.nodes[root] for root in case.roots)
    check_graph(case, graph, roots)
    expected = expected_components(case, graph)
    for components in (
        loops.components_with_sets,
        loops.components_with_numbers,
        loops.components_with_bounds,
    ):
        same_components(components(roots), expected, case, graph)
    for reachable in (loops.reachable_by_stack, loops.reachable_by_levels):
        assert reachable(roots) == nodes_at(graph, reached(case.links, case.roots))
    assert loops.breadth_first(roots) == expected_breadth_first(case, graph)
    if is_cyclic(case):
        refuses_a_cycle(lambda: loops.topological_by_counting(roots))
    else:
        topological(case, graph, loops.topological(roots))
        topological(case, graph, loops.topological_by_counting(roots))
    assert loops.dominators(roots[0]) == expected_dominators(case, graph)
    assert loops.dominators_by_paths(roots[0]) == expected_dominators(case, graph)


def check_names(case: Case) -> None:
    graph = named_nodes(case.links)
    roots = tuple(graph.nodes[root] for root in case.roots)
    check_graph(case, graph, roots)
    edges = {name: tuple(graph.successors(name)) for name in graph.nodes}
    assert loops.named_reachable(edges, roots) == nodes_at(graph, reached(case.links, case.roots))
    same_components(
        loops.named_components(edges, roots), expected_components(case, graph), case, graph
    )


def check_equal_names(case: Case) -> None:
    check_graph(
        case,
        Graph(
            tuple(map(name_of, range(len(case.links)))),
            lambda name: [name_of(target) for target in case.links[name.number]],
        ),
        tuple(map(name_of, case.roots)),
    )


def check_graph(case: Case, graph: Graph[N], roots: tuple[N, ...]) -> None:
    successors = graph.successors
    expected = nodes_at(graph, reached(case.links, case.roots))
    for reachable in (
        salix.reachable,
        c.reachable_copied,
        c.reachable_filled,
        c.reachable_queued,
        c.reachable_fetched_ahead,
        c.reachable_numbered,
    ):
        assert reachable(successors, roots) == expected, (reachable, case)
    in_order = expected_breadth_first(case, graph)
    assert [*c.breadth_first_by_numbering(successors, roots)] == in_order, case
    components = expected_components(case, graph)
    same_components(c.components_on_nodes(successors, roots), components, case, graph)
    same_components(c.components_by_numbering(successors, roots), components, case, graph)
    dominators = expected_dominators(case, graph)
    assert c.dominators_by_numbering(successors, roots[0]) == dominators, case
    if is_cyclic(case):
        refuses_a_cycle(lambda: c.topological_by_numbering(successors, roots))
    else:
        topological(case, graph, c.topological_by_numbering(successors, roots))
    check_snapshot(case, graph, roots)


def check_snapshot(case: Case, graph: Graph[N], roots: tuple[N, ...]) -> None:
    for build in (c.snapshot, c.snapshot_fetched_ahead):
        check_queries(case, graph, roots, build(graph.successors, graph.nodes))


def check_queries(
    case: Case, graph: Graph[N], roots: tuple[N, ...], snapshot: "c.Snapshot[N]"
) -> None:
    whole = Case(case.links, tuple(range(len(case.links))))
    found = nodes_at(graph, reached(case.links, case.roots))
    assert snapshot.nodes == graph.nodes
    assert snapshot.reachable(roots) == found
    assert snapshot.reachable_count(roots) == len(found)
    assert [*snapshot.breadth_first(roots)] == expected_breadth_first(case, graph)
    same_components(snapshot.components(), expected_components(whole, graph), whole, graph)
    assert snapshot.component_count() == len(expected_components(whole, graph))
    assert snapshot.dominators(roots[0]) == expected_dominators(case, graph)
    assert snapshot.dominated_count(roots[0]) == len(expected_dominators(case, graph))
    if is_cyclic(whole):
        refuses_a_cycle(snapshot.topological)
    else:
        topological(whole, graph, snapshot.topological())


def check_rustworkx(case: Case) -> None:
    import rivals

    graph = linked_nodes(case.links)
    roots = tuple(graph.nodes[root] for root in case.roots)
    moved = rivals.moved(graph.nodes)
    whole = Case(case.links, tuple(range(len(case.links))))
    assert rivals.reachable(moved, roots[0]) == c.snapshot(graph.successors, graph.nodes).reachable(
        roots[:1]
    )
    same_components(rivals.components(moved), expected_components(whole, graph), whole, graph)
    assert rivals.dominators(moved, roots[0]) == expected_dominators(case, graph)
    if is_cyclic(whole):
        refuses_a_cycle(lambda: rivals.topological(moved))
    else:
        topological(whole, graph, rivals.topological(moved))


def same_components(
    found: Iterable[Sequence[N]],
    expected: frozenset[frozenset[N]],
    case: Case,
    graph: Graph[N],
) -> None:
    groups = [*found]
    assert {frozenset(group) for group in groups} == expected, case
    assert sum(map(len, groups)) == sum(map(len, expected)), case
    numbers = numbers_of(graph)
    position: dict[int, int] = {
        numbers[node]: place for place, group in enumerate(groups) for node in group
    }
    assert all(
        position[target] <= position[number] for number in position for target in case.links[number]
    ), case


def topological(case: Case, graph: Graph[N], found: Sequence[N]) -> None:
    numbers = numbers_of(graph)
    position = {numbers[node]: place for place, node in enumerate(found)}
    assert len(position) == len(found), case
    assert position.keys() == reached(case.links, case.roots), case
    assert all(
        position[number] < position[target] for number in position for target in case.links[number]
    ), case


def refuses_a_cycle(function: Callable[[], object]) -> None:
    try:
        function()
    except ValueError:
        return
    raise AssertionError(function)


def numbers_of(graph: Graph[N]) -> Mapping[N, int]:
    return {node: number for number, node in enumerate(graph.nodes)}


def nodes_at(graph: Graph[N], numbers: Iterable[int]) -> frozenset[N]:
    return frozenset(graph.nodes[number] for number in numbers)


def reached(links: Links, roots: Iterable[int], without: int = -1) -> set[int]:
    found = {*roots} - {without}
    grown = found | {target for number in found for target in links[number]} - {without}
    while grown != found:
        found, grown = (
            grown,
            grown | {target for number in grown - found for target in links[number]} - {without},
        )

    return found


def is_cyclic(case: Case) -> bool:
    waiting = reached(case.links, case.roots)
    while free := {
        number for number in waiting if not any(target in waiting for target in case.links[number])
    }:
        waiting -= free

    return bool(waiting)


def expected_breadth_first(case: Case, graph: Graph[N]) -> list[N]:
    order = [*dict.fromkeys(case.roots)]
    for number in order:
        order.extend(dict.fromkeys(target for target in case.links[number] if target not in order))

    return [graph.nodes[number] for number in order]


def expected_components(case: Case, graph: Graph[N]) -> frozenset[frozenset[N]]:
    if len(case.links) > 1000:
        roots = [Node(number) for number in range(len(case.links))]
        for node, targets in zip(roots, case.links, strict=True):
            salix.set_field(node, "edges", tuple(roots[target] for target in targets))

        return frozenset(
            nodes_at(graph, (node.name for node in group))
            for group in loops.components_with_sets([roots[root] for root in case.roots])
        )

    from_each = {
        number: reached(case.links, (number,)) for number in reached(case.links, case.roots)
    }

    return frozenset(
        nodes_at(graph, (target for target in found if number in from_each[target]))
        for number, found in from_each.items()
    )


def expected_dominators(case: Case, graph: Graph[N]) -> dict[N, N]:
    root = case.roots[0]
    if len(case.links) > 1000:
        nodes = linked_nodes(case.links).nodes

        return {
            graph.nodes[node.name]: graph.nodes[dominator.name]
            for node, dominator in loops.dominators(nodes[root]).items()
        }

    found = reached(case.links, (root,))
    dominated = {number: found - reached(case.links, (root,), number) for number in found}
    dominators = {
        number: [other for other in found if number in dominated[other] and other != number]
        for number in found
    }

    return {
        graph.nodes[number]: graph.nodes[
            max(dominators[number], key=lambda other: len(dominators[other]), default=root)
        ]
        for number in found
    }


if __name__ == "__main__":
    CDLL(None).prctl(4, 0)
    main(str(Path(sys.argv[1]).resolve()), int(sys.argv[2]), int(sys.argv[3]))
