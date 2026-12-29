import argparse
import functools
import json
import re
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Final, Literal, NamedTuple, TypeAlias, TypeVar

from search import PROGRAM, empty_folder_of, environment_of, interpreter_of

INTERNAL_ERROR: Final = r"internal_errors=\(['\"]SystemError"
Item = TypeVar("Item")


class Replay(NamedTuple):
    statements: tuple[tuple[str, str], ...]
    actions: tuple[str, ...]
    lanes: tuple[tuple[str, ...], ...]


Symptom: TypeAlias = Literal["none", "crash", "SystemError"]
Fails: TypeAlias = Callable[[Replay], bool]


def main(arguments: argparse.Namespace) -> None:
    original, symptom = failing_replay(arguments)
    fails = functools.partial(replay_fails, arguments, symptom)
    print(f"{symptom} when replayed: {fails(original)}")
    smallest = reduced(fails, original)
    print(shown(smallest))
    print(f"the smallest one fails: {fails(smallest)}")
    print(output_of(arguments, "--replay", str(replay_file(arguments))).splitlines()[-1:])


def reduced(fails: Fails, replay: Replay) -> Replay:
    smaller = next((candidate for candidate in candidates(replay) if fails(candidate)), None)
    return replay if smaller is None else reduced(fails, smaller)


def candidates(replay: Replay) -> Iterator[Replay]:
    for size in (4, 2, 1):
        yield from (
            replay._replace(statements=without(replay.statements, index, size))
            for index in range(0, len(replay.statements), size)
        )
    for index in range(len(replay.actions)):
        yield replay._replace(actions=without(replay.actions, index, 1))
    for index in range(len(replay.lanes)):
        yield replay._replace(lanes=without(replay.lanes, index, 1))
        for position in range(len(replay.lanes[index])):
            yield replay._replace(
                lanes=(
                    *replay.lanes[:index],
                    without(replay.lanes[index], position, 1),
                    *replay.lanes[index + 1 :],
                )
            )
    for index, (target, source) in enumerate(replay.statements):
        lines = tuple(source.split("\n"))
        for line in range(2, len(lines)):
            yield replay._replace(
                statements=(
                    *replay.statements[:index],
                    (target, "\n".join(without(lines, line, 1))),
                    *replay.statements[index + 1 :],
                )
            )


def without(items: tuple[Item, ...], index: int, size: int) -> tuple[Item, ...]:
    return items[:index] + items[index + size :]


def replay_fails(arguments: argparse.Namespace, symptom: Symptom, replay: Replay) -> bool:
    replay_file(arguments).write_text(json.dumps(replay._asdict()), encoding="utf-8")
    return any(
        symptom_of(output_of(arguments, "--replay", str(replay_file(arguments)))) == symptom
        for _ in range(3 if replay.lanes else 1)
    )


def symptom_of(output: str) -> Symptom:
    return (
        "SystemError"
        if re.search(INTERNAL_ERROR, output)
        else "none"
        if output.endswith("done\n")
        else "crash"
    )


def failing_replay(arguments: argparse.Namespace) -> tuple[Replay, Symptom]:
    output = output_of(arguments, str(arguments.seed), "1", "--verbose")
    symptom = symptom_of(output)
    strikes = [
        line.split(maxsplit=2)[2]
        for line in re.split(INTERNAL_ERROR, output)[0].splitlines()
        if line.startswith("strike ")
    ]
    _, _, actions, lanes = json.loads(strikes[-1]) if strikes else (0, 0, (), ())
    return Replay(
        tuple(
            (target, source)
            for target, source in json.loads(
                output_of(arguments, str(arguments.seed), "1", "--show")
            )
        ),
        tuple(actions),
        tuple(map(tuple, lanes)),
    ), symptom


def output_of(arguments: argparse.Namespace, *rest: str) -> str:
    try:
        return subprocess.run(
            (
                str(arguments.capped),
                "2G",
                interpreter_of(arguments.version),
                str(PROGRAM),
                str(arguments.builds / arguments.version),
                *rest,
            ),
            cwd=empty_folder_of(arguments.folder),
            env=environment_of(arguments.allocator),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=False,
        ).stdout.decode(errors="replace")
    except subprocess.TimeoutExpired:
        return "done\n"


def replay_file(arguments: argparse.Namespace) -> Path:
    path: Path = arguments.folder / f"replay-{arguments.version}-{arguments.seed}.json"
    return path


def shown(replay: Replay) -> str:
    return "\n".join(
        (
            *(source for _, source in replay.statements),
            f"actions: {replay.actions}",
            f"lanes: {replay.lanes}",
        )
    )


def parsed() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("builds", type=lambda path: Path(path).resolve())
    parser.add_argument("version")
    parser.add_argument("allocator")
    parser.add_argument("seed", type=int)
    parser.add_argument("--capped", type=Path, required=True)
    parser.add_argument("--folder", type=lambda path: Path(path).resolve(), required=True)
    return parser.parse_args()


if __name__ == "__main__":
    main(parsed())
