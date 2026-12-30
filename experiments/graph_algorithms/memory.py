import gc
import sys
import tracemalloc
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import NamedTuple

import graph_algorithms as c
import loops
import rivals
from graphs import linked_nodes, links_of, named_edges, named_nodes

PAGE = 4096


class Spent(NamedTuple):
    kept: int
    peak: int
    resident: int


def main(library: str, shape: str, size: str) -> None:
    links = links_of(shape.removeprefix("named-"), int(size), Path(library))
    print(
        sys.version.split(" (")[0],
        shape,
        f"{len(links)} nodes, {sum(map(len, links))} edges, bytes per node: kept, peak, resident",
    )
    gc.disable()
    for name, work in (
        named_work(links) if shape.startswith("named-") else node_work(links)
    ).items():
        spent = measured(work)
        print(f"  {name:38}", *(f"{count / len(links):8.1f}" for count in spent))


def node_work(links: tuple[tuple[int, ...], ...]) -> Mapping[str, Callable[[], object]]:
    graph = linked_nodes(links)
    snapshot = c.snapshot(graph.successors, graph.nodes)
    moved = rivals.moved(graph.nodes)

    return {
        "the nodes themselves": lambda: linked_nodes(links),
        "snapshot": lambda: c.snapshot(graph.successors, graph.nodes),
        "rustworkx": lambda: rivals.moved(graph.nodes),
        "components: Python, numbers": lambda: loops.components_with_numbers(graph.nodes),
        "components: C, on nodes": lambda: c.components_on_nodes(graph.successors, graph.nodes),
        "components: C, numbered": lambda: c.components_by_numbering(graph.successors, graph.nodes),
        "components: snapshot": snapshot.components,
        "components: rustworkx": lambda: rivals.components(moved),
    }


def named_work(links: tuple[tuple[int, ...], ...]) -> Mapping[str, Callable[[], object]]:
    graph = named_nodes(links)
    edges = named_edges(graph)

    return {
        "the nodes and their dict": lambda: named_nodes(links),
        "snapshot": lambda: c.snapshot(graph.successors, graph.nodes),
        "components: Python, numbers": lambda: loops.named_components(edges, graph.nodes),
        "components: C, on nodes": lambda: c.components_on_nodes(graph.successors, graph.nodes),
    }


def measured(work: Callable[[], object]) -> Spent:
    resident_before = resident()
    result = work()
    resident_after = resident()
    del result
    gc.collect()
    tracemalloc.start()
    result = work()
    kept, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    del result
    gc.collect()

    return Spent(kept, peak, resident_after - resident_before)


def resident() -> int:
    return int(Path("/proc/self/statm").read_text().split()[1]) * PAGE


if __name__ == "__main__":
    main(*sys.argv[1:4])
