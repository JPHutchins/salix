import sys
from collections.abc import Callable, Iterable
from functools import reduce
from typing import Any, NamedTuple, TypeAlias

import graph_algorithms as c

import salix


class Frozen(salix.Struct, eq=False):
    name: str
    edges: Iterable[Any] = ()


class Writable(salix.Struct, eq=False, frozen=False):
    name: str
    edges: Iterable[Any] = ()


class Hashed(salix.Struct):
    leaf: object
    edges: tuple["Hashed", ...] = ()


class Name(salix.Struct):
    text: str


class Labelled(salix.Struct):
    name: Name
    label: str

    def __hash__(self) -> int:
        return hash(self.name)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Labelled) and self.name == other.name


class Counted:
    hashes = 0

    def __hash__(self) -> int:
        Counted.hashes += 1
        return 1


Node: TypeAlias = Frozen | Writable


class Attempt(NamedTuple):
    name: str
    node_class: Callable[[str, Iterable[Node]], Node]
    edges: Callable[[Iterable[Node]], Iterable[Node]]
    change: Callable[[Node, Node], object]


ATTEMPTS = (
    Attempt(
        "frozen, tuple: node.edges = ...", Frozen, tuple, lambda a, b: setattr(a, "edges", (b,))
    ),
    Attempt(
        "frozen, tuple: object.__setattr__",
        Frozen,
        tuple,
        lambda a, b: object.__setattr__(a, "edges", (b,)),
    ),
    Attempt(
        "frozen, tuple: Frozen.edges.__set__",
        Frozen,
        tuple,
        lambda a, b: Frozen.__dict__["edges"].__set__(a, (b,)),
    ),
    Attempt(
        "frozen, tuple: __init__ again",
        Frozen,
        tuple,
        lambda a, b: a.__init__("a", (b,)),  # type: ignore[misc]
    ),
    Attempt(
        "frozen, tuple: salix.set_field",
        Frozen,
        tuple,
        lambda a, b: salix.set_field(a, "edges", (b,)),
    ),
    Attempt("frozen, list: append", Frozen, list, lambda a, b: a.edges.append(b)),  # type: ignore[attr-defined]
    Attempt(
        "frozen=False: node.edges = ...", Writable, tuple, lambda a, b: setattr(a, "edges", (b,))
    ),
)


def main() -> None:
    print(sys.version.split(" (")[0])
    for attempt in ATTEMPTS:
        print(f"  {attempt.name:42}{outcome(attempt)}")
    print(f"  frozen=False subclass of a frozen class: {refusal(writable_child)}")
    print(f"  frozen subclass of a frozen=False class: {refusal(frozen_child)}")
    print(f"  hashes of the leaf below N levels of 2 equal edges: {leaf_hashes()}")
    print(f"  two equal nodes with different labels: {equal_nodes()}")


def outcome(attempt: Attempt) -> str:
    before, after = attempt.node_class("before", ()), attempt.node_class("after", ())
    root = attempt.node_class("root", attempt.edges((before,)))
    snapshot = c.snapshot(edges_of, (root,))
    try:
        attempt.change(root, after)
    except (AttributeError, TypeError) as error:
        return f"refused, {type(error).__name__}"

    return (
        "possible, the snapshot is out of date"
        if snapshot.reachable((root,)) != salix.reachable(edges_of, (root,))
        else "no effect"
    )


def refusal(declare: Callable[[], type]) -> str:
    try:
        declare()
    except TypeError as error:
        return f"refused, {error}"

    return "possible"


def writable_child() -> type:
    class Child(Frozen, frozen=False, eq=False): ...  # type: ignore[misc]

    return Child


def frozen_child() -> type:
    class Child(Writable, eq=False): ...  # type: ignore[misc]

    return Child


def edges_of(node: Node) -> Iterable[Node]:
    return node.edges


def leaf_hashes() -> dict[int, int]:
    return {depth: hashes_below(depth) for depth in (5, 10, 15, 20)}


def hashes_below(depth: int) -> int:
    root = reduce(lambda node, _: Hashed(None, (node, node)), range(depth), Hashed(Counted()))
    before = Counted.hashes
    hash(root)

    return Counted.hashes - before


def equal_nodes() -> str:
    first, second = Labelled(Name("x"), "first"), Labelled(Name("x"), "second")
    asked: list[str] = []

    def successors(node: Labelled) -> tuple[Labelled, ...]:
        asked.append(node.label)
        return ()

    found = {
        "reachable": [node.label for node in salix.reachable(successors, (first, second))],
        "snapshot": [node.label for node in c.snapshot(successors, (first, second)).nodes],
    }

    return f"{found}, successors asked for {asked}"


if __name__ == "__main__":
    main()
