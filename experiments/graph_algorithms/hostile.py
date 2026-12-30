import gc
import sys
import weakref
from collections.abc import Callable, Iterable
from ctypes import CDLL
from typing import TypeAlias

import graph_algorithms as c

import salix

Function: TypeAlias = Callable[[Callable[["Hostile"], Iterable["Hostile"]], "Hostile"], object]


class Hostile(salix.Struct, eq=False, frozen=False, weakref=True):
    number: int
    edges: "list[Hostile]"
    when_hashed: Callable[["Hostile"], object] = id
    when_compared: Callable[["Hostile"], object] = id

    def __hash__(self) -> int:
        self.when_hashed(self)
        return self.number % 2

    def __eq__(self, other: object) -> bool:
        self.when_compared(self)
        return isinstance(other, Hostile) and self.number == other.number


class Holder(salix.Struct, eq=False, frozen=False, weakref=True):
    held: object = None
    edges: "tuple[Holder, ...]" = ()


class Expected(Exception): ...


FUNCTIONS: dict[str, Function] = {
    "components_on_nodes": lambda successors, root: c.components_on_nodes(successors, (root,)),
    "components_by_numbering": lambda successors, root: c.components_by_numbering(
        successors, (root,)
    ),
    "dominators_by_numbering": c.dominators_by_numbering,
    "breadth_first": lambda successors, root: c.breadth_first_by_numbering(successors, (root,)),
    "snapshot": lambda successors, root: c.snapshot(successors, (root,)).reachable((root,)),
}


def main() -> None:
    for name, function in FUNCTIONS.items():
        errors_get_out(function)
        lists_change_in_the_middle(function)
        fresh_nodes_are_held(function)
        references_balance(function)
        print(name, "ok")
    unknown_root_is_refused()
    cycle_through_a_snapshot_is_collected()
    print("snapshot's own checks ok")


def graph(size: int = 40, **hooks: Callable[[Hostile], object]) -> Hostile:
    nodes = [Hostile(number, [], **hooks) for number in range(size)]
    for number, node in enumerate(nodes):
        node.edges = [nodes[(number * step + 1) % size] for step in (1, 2, 3)]

    return nodes[0]


def edges_of(node: Hostile) -> Iterable[Hostile]:
    return node.edges


def fail(node: Hostile) -> object:
    raise Expected(node.number)


def forget(node: Hostile) -> object:
    node.edges.clear()

    return gc.collect(0)


def errors_get_out(function: Function) -> None:
    raises(lambda: function(edges_of, graph(when_hashed=fail)))
    raises(lambda: function(edges_of, graph(when_compared=fail)))
    raises(lambda: function(lambda node: [node, fail(node)], graph()))  # type: ignore[list-item]
    raises(lambda: function(lambda node: 1, graph()), TypeError)  # type: ignore[arg-type,return-value]


def lists_change_in_the_middle(function: Function) -> None:
    function(edges_of, graph(when_compared=forget))
    function(edges_of, graph(when_hashed=forget))


def fresh_nodes_are_held(function: Function) -> None:
    function(
        lambda node: (Hostile((node.number * step + 1) % 50, []) for step in (1, 2, 3)),
        Hostile(0, []),
    )


def references_balance(function: Function) -> None:
    root = graph()
    function(edges_of, root)
    before = counts(root)
    for _ in range(20):
        function(edges_of, root)
        raises(lambda: function(lambda node: node.edges if node.number != 7 else fail(node), root))  # type: ignore[arg-type,return-value]
    assert counts(root) == before


def counts(root: Hostile) -> list[tuple[int, int]]:
    return sorted(
        (node.number, sys.getrefcount(node) + sys.getrefcount(node.edges))
        for node in salix.reachable(edges_of, (root,))
    )


def unknown_root_is_refused() -> None:
    snapshot = c.snapshot(edges_of, (graph(),))
    raises(lambda: snapshot.reachable((Hostile(1000, []),)), KeyError)
    raises(lambda: snapshot.dominators(Hostile(1000, [])), KeyError)


def cycle_through_a_snapshot_is_collected() -> None:
    node = Holder()
    node.held = c.snapshot(salix.getter(Holder, Holder.edges), (node,))
    alive = weakref.ref(node)
    del node
    gc.collect()
    assert alive() is None


def raises(function: Callable[[], object], expected: type[Exception] = Expected) -> None:
    try:
        function()
    except expected:
        return
    raise AssertionError(expected)


if __name__ == "__main__":
    CDLL(None).prctl(4, 0)
    main()
