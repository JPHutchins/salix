import json
import sys
from collections.abc import Iterator, Mapping
from math import ceil
from pathlib import Path
from typing import NamedTuple

ALGORITHMS = {
    "reachable": ("salix", "C, numbered", "snapshot, frozenset", "rustworkx"),
    "components": ("C, on nodes", "C, numbered", "snapshot", "rustworkx"),
    "dominators": ("C, numbered", "snapshot", "rustworkx"),
    "topological": ("C, numbered", "snapshot", "rustworkx"),
}


class Row(NamedTuple):
    version: str
    shape: str
    nodes: int
    reached: int
    operation: str
    instructions: int


def main(*paths: str) -> None:
    rows = [row for path in paths for row in rows_of(Path(path))]
    for group in dict.fromkeys((row.version, row.shape, row.nodes, row.reached) for row in rows):
        version, shape, nodes, reached = group
        costs = {
            row.operation: row.instructions / nodes for row in rows if row[: len(group)] == group
        }
        print(
            f"{version} {shape}: {nodes} nodes, {reached} reached, "
            "instructions per node of the graph"
        )
        print(
            f"  build: snapshot {costs['build: snapshot']:.0f}, "
            f"rustworkx {costs.get('build: rustworkx', 0):.0f}"
        )
        for algorithm, rivals in ALGORITHMS.items():
            show(algorithm, rivals, costs)


def rows_of(path: Path) -> Iterator[Row]:
    for found in map(json.loads, path.read_text().splitlines()):
        yield Row(
            found["version"].replace(" free-threading build", "t"),
            found["shape"],
            found["nodes"],
            found["reached"],
            found["operation"],
            min(found["instructions"])
            if isinstance(found["instructions"], list)
            else found["instructions"],
        )


def show(algorithm: str, rivals: tuple[str, ...], costs: Mapping[str, float]) -> None:
    python = [cost for name, cost in costs.items() if name.startswith(f"{algorithm}: Python")]
    if not python:
        return
    best = min(python)
    found = {
        rival: costs[f"{algorithm}: {rival}"]
        for rival in rivals
        if f"{algorithm}: {rival}" in costs
    }
    print(
        f"  {algorithm:12} Python {best:7.0f}",
        *(f"{rival} {cost:.0f} ({best / cost:.1f}x)" for rival, cost in found.items()),
        *(
            f"snapshot pays after {paid_after(costs['build: snapshot'], found[name], other)} against {label}"
            for name in found
            if name.startswith("snapshot")
            for label, other in (("Python", best), (rivals[0], found[rivals[0]]))
        ),
        sep="; ",
    )


def paid_after(build: float, query: float, rival: float) -> str:
    return str(ceil(build / (rival - query))) if rival > query else "never"


if __name__ == "__main__":
    main(*sys.argv[1:])
