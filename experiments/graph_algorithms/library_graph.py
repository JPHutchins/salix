import ast
import json
import sys
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import NamedTuple, TypeAlias

Definition: TypeAlias = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
FEW = 3
CANDIDATES = 100


class Defined(NamedTuple):
    module: str
    name: str
    used: tuple[str, ...]


def main(library: Path, output: Path) -> None:
    output.write_text(json.dumps(widest_first(links(tuple(definitions(library))))))


def widest_first(links: list[list[int]]) -> list[list[int]]:
    candidates = sorted(range(len(links)), key=lambda number: -len(links[number]))[:CANDIDATES]
    widest = max(candidates, key=lambda number: len(reached(links, number)))
    swapped = {0: widest, widest: 0}

    return [
        [swapped.get(target, target) for target in links[swapped.get(number, number)]]
        for number in range(len(links))
    ]


def reached(links: list[list[int]], root: int) -> set[int]:
    found = {root}
    waiting = [root]
    while waiting:
        new = {*links[waiting.pop()]} - found
        found |= new
        waiting.extend(new)

    return found


def links(defined: tuple[Defined, ...]) -> list[list[int]]:
    everywhere = numbers_by(defined, lambda each: each.name)
    in_module = numbers_by(defined, lambda each: f"{each.module}:{each.name}")

    return [
        [
            number
            for name in each.used
            for number in in_module.get(f"{each.module}:{name}", few(everywhere.get(name, ())))
        ]
        for each in defined
    ]


def few(numbers: tuple[int, ...]) -> tuple[int, ...]:
    return numbers if len(numbers) <= FEW else ()


def numbers_by(
    defined: tuple[Defined, ...], key: Callable[[Defined], str]
) -> Mapping[str, tuple[int, ...]]:
    found: dict[str, list[int]] = defaultdict(list)
    for number, each in enumerate(defined):
        found[key(each)].append(number)

    return {name: tuple(numbers) for name, numbers in found.items()}


def definitions(library: Path) -> Iterator[Defined]:
    for path in sorted(library.rglob("*.py")):
        if "site-packages" in path.parts:
            continue
        for node in ast.walk(parsed(path)):
            if isinstance(node, Definition):
                yield Defined(str(path.relative_to(library)), node.name, tuple(used_names(node)))


def parsed(path: Path) -> ast.Module:
    try:
        return ast.parse(path.read_bytes())
    except SyntaxError:
        return ast.Module([], [])


def used_names(definition: Definition) -> Iterator[str]:
    for node in ast.walk(definition):
        match node:
            case ast.Call(func=ast.Name(id=name) | ast.Attribute(attr=name)):
                yield name


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
