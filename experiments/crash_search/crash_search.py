import argparse
import ctypes
import faulthandler
import gc
import hashlib
import json
import os
import sys
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    import hostile

PROGRAMS_PER_RACE: Final = 3
SECONDS_PER_PROGRAM: Final = 6

ctypes.CDLL(None).prctl(4, 0)


def main(arguments: argparse.Namespace) -> None:
    sys.path.insert(0, str(arguments.build))
    import grammar
    import hostile

    import salix

    assert Path(salix.__file__).is_relative_to(arguments.build), salix.__file__
    sys.unraisablehook = hostile.record_unraisable
    sys.setrecursionlimit(400)
    warnings.simplefilter("ignore")
    gc.collect()
    gc.freeze()

    def reports(seed: int) -> Iterator[hostile.Report]:
        program = grammar.program_of(seed)
        dry = hostile.execute(program.statements, None)
        yield dry
        for number, strike in enumerate(grammar.strikes_of(seed, program, dry.outcomes)):
            if arguments.verbose:
                announce(f"strike {number} {json.dumps((*strike, ()))}")
            yield hostile.execute(program.statements, strike)
        if threads_run_at_once() and seed % PROGRAMS_PER_RACE == 0:
            lanes = grammar.lanes_of(seed, program)
            if arguments.verbose:
                announce(f"strike race {json.dumps((0, 0, (), lanes))}")
            yield hostile.race(program.statements, lanes)

    if arguments.replay is not None:
        faulthandler.dump_traceback_later(SECONDS_PER_PROGRAM, exit=True, file=sys.stdout)
        replay = json.loads(arguments.replay.read_text(encoding="utf-8"))
        statements = tuple(hostile.Statement(*statement) for statement in replay["statements"])
        actions = tuple(replay["actions"])
        if replay["lanes"]:
            announce(
                f"outcomes {hostile.race(statements, tuple(tuple(lane) for lane in replay['lanes']))}"
            )
        else:
            dry = hostile.execute(statements, None)
            announce(f"outcomes {dry}")
            for index, outcome in enumerate(dry.outcomes):
                for call in range(1, outcome.calls + 1 if actions else 1):
                    announce(f"strike {index} {call}")
                    announce(
                        f"outcomes {hostile.execute(statements, hostile.Strike(index, call, actions))}"
                    )
        announce("done")
        return

    if arguments.show:
        for seed in range(arguments.first, arguments.first + arguments.count):
            print(json.dumps(grammar.program_of(seed).statements))
        return

    for seed in range(arguments.first, arguments.first + arguments.count):
        faulthandler.dump_traceback_later(SECONDS_PER_PROGRAM, exit=True, file=sys.stdout)
        announce(f"begin {seed}")
        results = tuple(shown(result) if arguments.verbose else result for result in reports(seed))
        gc.freeze()
        announce(
            f"end {seed} {hashlib.sha256(repr([outcome.answer for result in results for outcome in result.outcomes]).encode()).hexdigest()[:16]} {tuple(error for result in results for error in result.internal_errors)!r}"
        )
    announce("done")


def threads_run_at_once() -> bool:
    return not getattr(sys, "_is_gil_enabled", lambda: True)()


def shown(report: "hostile.Report") -> "hostile.Report":
    announce(f"outcomes {report}")
    return report


def announce(line: str) -> None:
    os.write(1, f"{line}\n".encode(errors="replace"))


def parsed() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("build", type=lambda path: Path(path).resolve())
    parser.add_argument("first", type=int, nargs="?", default=0)
    parser.add_argument("count", type=int, nargs="?", default=1)
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--show", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    main(parsed())
