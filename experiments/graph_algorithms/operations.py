import gc
from collections.abc import Callable, Mapping
from graphlib import TopologicalSorter
from pathlib import Path
from typing import NamedTuple, TypeAlias

import graph_algorithms as c
import loops
import rivals
from graphs import Graph, Name, Node, linked_nodes, links_of, named_edges, named_nodes

import salix

Operation: TypeAlias = Callable[[], object]


class Prepared(NamedTuple):
    nodes: int
    edges: int
    reached: int
    operations: Mapping[str, Operation]


def prepared(shape: str, size: int, library: Path) -> Prepared:
    links = links_of(shape.removeprefix("named-"), size, library)
    operations = (
        named_operations(named_nodes(links))
        if shape.startswith("named-")
        else node_operations(linked_nodes(links), shape in ("acyclic", "ontology"))
    )
    reached = operations["reachable: snapshot, count"]()
    assert isinstance(reached, int)
    gc.collect()
    gc.disable()

    return Prepared(len(links), sum(map(len, links)), reached, operations)


def node_operations(graph: Graph[Node], acyclic: bool) -> Mapping[str, Operation]:
    successors, nodes = graph.successors, graph.nodes
    root = (nodes[-1] if acyclic and not nodes[0].edges else nodes[0],)
    snapshot = c.snapshot(successors, nodes)
    moved = rivals.moved(nodes)

    return {
        "reachable: Python, stack": lambda: loops.reachable_by_stack(root),
        "reachable: Python, levels": lambda: loops.reachable_by_levels(root),
        "reachable: salix": lambda: salix.reachable(successors, root),
        "reachable: C, copied": lambda: c.reachable_copied(successors, root),
        "reachable: C, filled": lambda: c.reachable_filled(successors, root),
        "reachable: C, queued": lambda: c.reachable_queued(successors, root),
        "reachable: C, fetched ahead": lambda: c.reachable_fetched_ahead(successors, root),
        "reachable: C, numbered": lambda: c.reachable_numbered(successors, root),
        "reachable: snapshot, frozenset": lambda: snapshot.reachable(root),
        "reachable: snapshot, tuple": lambda: snapshot.breadth_first(root),
        "reachable: snapshot, count": lambda: snapshot.reachable_count(root),
        "reachable: rustworkx": lambda: rivals.reachable(moved, root[0]),
        "reachable: rustworkx, count": lambda: rivals.reachable_count(moved, root[0]),
        "breadth first: Python": lambda: loops.breadth_first(root),
        "breadth first: C, numbered": lambda: c.breadth_first_by_numbering(successors, root),
        "components: Python, sets": lambda: loops.components_with_sets(nodes),
        "components: Python, numbers": lambda: loops.components_with_numbers(nodes),
        "components: Python, bounds": lambda: loops.components_with_bounds(nodes),
        "components: C, on nodes": lambda: c.components_on_nodes(successors, nodes),
        "components: C, numbered": lambda: c.components_by_numbering(successors, nodes),
        "components: snapshot": snapshot.components,
        "components: snapshot, count": snapshot.component_count,
        "components: rustworkx": lambda: rivals.components(moved),
        "components: rustworkx, count": lambda: rivals.component_count(moved),
        "dominators: Python": lambda: loops.dominators(root[0]),
        "dominators: Python, paths": lambda: loops.dominators_by_paths(root[0]),
        "dominators: C, numbered": lambda: c.dominators_by_numbering(successors, root[0]),
        "dominators: snapshot": lambda: snapshot.dominators(root[0]),
        "dominators: snapshot, count": lambda: snapshot.dominated_count(root[0]),
        "dominators: rustworkx": lambda: rivals.dominators(moved, root[0]),
        **(topological_operations(graph, snapshot, moved) if acyclic else {}),
        "build: snapshot": lambda: c.snapshot(successors, nodes),
        "build: snapshot, fetched ahead": lambda: c.snapshot_fetched_ahead(successors, nodes),
        "build: snapshot from the root": lambda: c.snapshot(successors, root),
        "build: from the root, fetched ahead": lambda: c.snapshot_fetched_ahead(successors, root),
        "build: rustworkx": lambda: rivals.moved(nodes),
    }


def topological_operations(
    graph: Graph[Node], snapshot: "c.Snapshot[Node]", moved: rivals.Moved
) -> Mapping[str, Operation]:
    successors, nodes = graph.successors, graph.nodes

    return {
        "topological: Python, depth first": lambda: loops.topological(nodes),
        "topological: Python, counting": lambda: loops.topological_by_counting(nodes),
        "topological: graphlib": lambda: [
            *TopologicalSorter({node: node.edges for node in nodes}).static_order()
        ],
        "topological: C, numbered": lambda: c.topological_by_numbering(successors, nodes),
        "topological: snapshot": snapshot.topological,
        "topological: snapshot, count": snapshot.topological_count,
        "topological: rustworkx": lambda: rivals.topological(moved),
    }


def named_operations(graph: Graph[Name]) -> Mapping[str, Operation]:
    successors, nodes = graph.successors, graph.nodes
    edges = named_edges(graph)
    root = nodes[:1]
    snapshot = c.snapshot(successors, nodes)

    return {
        "reachable: Python, stack": lambda: loops.named_reachable(edges, root),
        "reachable: salix": lambda: salix.reachable(successors, root),
        "reachable: C, numbered": lambda: c.reachable_numbered(successors, root),
        "reachable: snapshot, frozenset": lambda: snapshot.reachable(root),
        "reachable: snapshot, tuple": lambda: snapshot.breadth_first(root),
        "reachable: snapshot, count": lambda: snapshot.reachable_count(root),
        "breadth first: C, numbered": lambda: c.breadth_first_by_numbering(successors, root),
        "components: Python, numbers": lambda: loops.named_components(edges, nodes),
        "components: C, on nodes": lambda: c.components_on_nodes(successors, nodes),
        "components: C, numbered": lambda: c.components_by_numbering(successors, nodes),
        "components: snapshot": snapshot.components,
        "components: snapshot, count": snapshot.component_count,
        "dominators: C, numbered": lambda: c.dominators_by_numbering(successors, root[0]),
        "dominators: snapshot": lambda: snapshot.dominators(root[0]),
        "build: snapshot": lambda: c.snapshot(successors, nodes),
    }
