import json
import random
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Generic, NamedTuple, TypeAlias, TypeVar

import salix

Links: TypeAlias = tuple[tuple[int, ...], ...]
N = TypeVar("N")
NEAR = 50


class Graph(NamedTuple, Generic[N]):
    nodes: tuple[N, ...]
    successors: Callable[[N], Iterable[N]]


class Node(salix.Struct, eq=False):
    name: int
    edges: "tuple[Node, ...]" = ()


class Name(salix.Struct):
    package: str
    number: int


def linked_nodes(links: Links) -> Graph[Node]:
    nodes = tuple(map(Node, range(len(links))))
    for node, targets in zip(nodes, links, strict=True):
        salix.set_field(node, "edges", tuple(nodes[target] for target in targets))

    return Graph(nodes, salix.getter(Node, Node.edges))


def named_nodes(links: Links) -> Graph[Name]:
    names = tuple(name_of(number) for number in range(len(links)))
    edges = {
        name: tuple(names[target] for target in targets)
        for name, targets in zip(names, links, strict=True)
    }

    return Graph(names, edges.__getitem__)


def name_of(number: int) -> Name:
    return Name(f"package{number % 100}", number)


def named_edges(graph: Graph[Name]) -> Mapping[Name, tuple[Name, ...]]:
    return {name: tuple(graph.successors(name)) for name in graph.nodes}


def random_links(size: int, seed: int = 1) -> Links:
    source = random.Random(seed)

    return tuple(tuple(source.randrange(size) for _ in range(4)) for _ in range(size))


def acyclic_links(size: int, seed: int = 1) -> Links:
    source = random.Random(seed)

    return tuple(
        tuple(source.randrange(number + 1, size) for _ in range(4)) if number + 1 < size else ()
        for number in range(size)
    )


def near_links(size: int, seed: int = 1) -> Links:
    source = random.Random(seed)

    return tuple(
        tuple((number + source.randrange(1, NEAR)) % size for _ in range(4))
        for number in range(size)
    )


def ontology_links() -> Links:
    source = random.Random(1)
    sizes = (1, 3, 30, 150, 700, 2000, 4500, 7000, 8000, 6500, 4500, 2700, 1200, 500, 180, 36)
    starts = tuple(sum(sizes[:level]) for level in range(len(sizes)))

    return tuple(
        tuple({parent(source, starts, sizes, level) for _ in range(source.choice((1, 1, 2, 2, 3)))})
        if level
        else ()
        for level, size in enumerate(sizes)
        for _ in range(size)
    )


def parent(
    source: random.Random, starts: tuple[int, ...], sizes: tuple[int, ...], level: int
) -> int:
    above = level - source.choice((1, 1, 1, 2)) if level > 1 else 0

    return starts[above] + source.randrange(sizes[above])


def stored_links(path: Path) -> Links:
    return tuple(map(tuple, json.loads(path.read_text())))


def links_of(kind: str, size: int, library: Path) -> Links:
    match kind:
        case "random":
            return random_links(size)
        case "acyclic":
            return acyclic_links(size)
        case "near":
            return near_links(size)
        case "ontology":
            return ontology_links()
        case "library":
            return stored_links(library)
        case _:
            raise ValueError(kind)
