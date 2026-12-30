import gc
import random
import sys
import sysconfig
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import TypeAlias

import graph_algorithms as c
import loops
from graphs import Graph, Node, linked_nodes, links_of
from operations import Operation, prepared

import salix

FREE_THREADED = bool(sysconfig.get_config_var("Py_GIL_DISABLED"))
Query: TypeAlias = Callable[[Node], object]
Asked: TypeAlias = Callable[["c.Snapshot[Node]", tuple[Node]], object]
SAMPLE = 2000
BATCH = 20


def main(build: str, library: str, seconds: str, threads: str, largest: str) -> None:
    assert all(str(module.__file__).startswith(build) for module in (salix, c))
    print(sys.version.split(" (")[0], flush=True)
    for shape, size in (
        ("random", 1_000),
        ("random", 4_000),
        ("random", 100_000),
        ("near", 100_000),
        ("acyclic", 100_000),
        ("named-random", 100_000),
        ("library", 0),
        ("random", 1_000_000),
    ):
        if size <= int(largest):
            one_thread(shape, size, Path(library), float(seconds))
    many_threads(float(seconds), int(threads))


def one_thread(shape: str, size: int, library: Path, seconds: float) -> None:
    work = prepared(shape, size, library)
    print(f"{shape}, {work.nodes} nodes, {work.reached} reached: ns per node of the graph")
    for name, operation in work.operations.items():
        print(f"  {name:38}{fastest(operation, seconds) / work.nodes * 1e9:10.1f}", flush=True)
    gc.enable()


def fastest(operation: Operation, seconds: float) -> float:
    ends = time.perf_counter() + seconds
    best = timed(operation)
    while time.perf_counter() < ends:
        best = min(best, timed(operation))

    return best


def timed(operation: Operation) -> float:
    began = time.perf_counter()
    operation()

    return time.perf_counter() - began


def many_threads(seconds: float, most: int) -> None:
    graph = linked_nodes(links_of("ontology", 0, Path()))
    counts = [count for count in (1, 2, 4, 8, 16, 32) if count <= most]
    print("one shared graph, 38000 terms: thousand queries a second, and times one thread")
    print(f"  {'':34}", *(f"{count:14}" for count in counts))
    for name, query in queries(graph).items():
        rates = [rate(query, graph.nodes, count, seconds) for count in counts]
        print(
            f"  {name:34}",
            *(f"{each / 1000:8.1f} x{each / rates[0]:4.1f}" for each in rates),
            flush=True,
        )


def queries(graph: Graph[Node]) -> Mapping[str, Callable[[], Query]]:
    snapshot = c.snapshot(graph.successors, graph.nodes)

    return {
        "Python, stack": lambda: by_python,
        "salix.reachable, one getter": lambda: by_salix(graph.successors),
        "salix.reachable, a getter each": lambda: by_salix(salix.getter(Node, Node.edges)),
        "snapshot, frozenset": lambda: by_snapshot(snapshot, c.Snapshot.reachable),
        "snapshot, tuple": lambda: by_snapshot(snapshot, c.Snapshot.breadth_first),
        "snapshot, count": lambda: by_snapshot(snapshot, c.Snapshot.reachable_count),
        "snapshot, all components": lambda: all_components(snapshot),
    }


def by_python(node: Node) -> object:
    return loops.reachable_by_stack((node,))


def by_salix(successors: Callable[[Node], Iterable[Node]]) -> Query:
    def query(node: Node, successors: Callable[[Node], Iterable[Node]] = successors) -> object:
        return salix.reachable(successors, (node,))

    return query


def by_snapshot(snapshot: "c.Snapshot[Node]", method: Asked) -> Query:
    def query(
        node: Node, snapshot: "c.Snapshot[Node]" = snapshot, method: Asked = method
    ) -> object:
        return method(snapshot, (node,))

    return query


def all_components(snapshot: "c.Snapshot[Node]") -> Query:
    def query(node: Node, snapshot: "c.Snapshot[Node]" = snapshot) -> object:
        return snapshot.component_count()

    return query


def rate(
    make_query: Callable[[], Query], nodes: Sequence[Node], threads: int, seconds: float
) -> float:
    start = threading.Barrier(threads + 1)
    stop = threading.Event()
    done = [0] * threads

    def work(number: int) -> None:
        sample = random.Random(number).sample(nodes, SAMPLE)
        query = make_query()
        start.wait()
        count = 0
        while not stop.is_set():
            for node in sample[count % SAMPLE : count % SAMPLE + BATCH]:
                query(node)
            count += BATCH
        done[number] = count

    running = [threading.Thread(target=work, args=(number,)) for number in range(threads)]
    for thread in running:
        thread.start()
    start.wait()
    began = time.perf_counter()
    time.sleep(seconds)
    stop.set()
    for thread in running:
        thread.join()

    return sum(done) / (time.perf_counter() - began)


if __name__ == "__main__":
    main(*sys.argv[1:6])
