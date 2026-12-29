import argparse
import functools
import json
import os
import re
import signal
import subprocess
import threading
import time
from collections.abc import Iterable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Final, NamedTuple

ALLOCATORS: Final = ("default", "debug")
PROGRAM: Final = Path(__file__).with_name("crash_search.py")
LIMITS: Final = ("timeout", "memory")
SECONDS_PER_PROCESS: Final = 40
UNKNOWN_PLACE: Final = "unknown"
REPETITIONS_OF_A_RACE: Final = 6
SLOWDOWN_WITHOUT_GIL: Final = 5
ONE_DEBUGGER: Final = threading.Lock()


class Finding(NamedTuple):
    kind: str
    version: str
    allocator: str
    seed: int
    first: int
    detail: str
    place: str
    repeated: bool
    minutes: float


class Failure(NamedTuple):
    first: int
    reason: str


class Run(NamedTuple):
    digests: dict[int, str]
    internal_errors: dict[int, str]
    failures: dict[int, Failure]


class Search(NamedTuple):
    builds: Path
    versions: tuple[str, ...]
    first: int
    programs: int
    chunk: int
    minutes: float
    processes: int
    capped: Path
    log: Path
    started: float

    def minutes_used(self) -> float:
        return (time.monotonic() - self.started) / 60


def main(search: Search) -> None:
    search.log.parent.mkdir(parents=True, exist_ok=True)
    with (
        ThreadPoolExecutor(search.processes) as pool,
        search.log.open("a", encoding="utf-8") as log,
    ):
        programs = 0
        for version, first, count, findings in completed_chunks(search, pool):
            programs += count
            for finding in findings:
                log.write(json.dumps(finding._asdict()) + "\n")
            log.write(
                json.dumps(
                    {
                        "version": version,
                        "first": first,
                        "count": count,
                        "minutes": search.minutes_used(),
                    }
                )
                + "\n"
            )
            log.flush()
        print(f"{programs} programs in {search.minutes_used():.1f} minutes")


def completed_chunks(
    search: Search, pool: ThreadPoolExecutor
) -> Iterator[tuple[str, int, int, tuple[Finding, ...]]]:
    chunks = chunks_of(search)
    pending: set[Future[tuple[str, int, int, tuple[Finding, ...]]]] = set()
    while True:
        while len(pending) < search.processes and search.minutes_used() < search.minutes:
            chunk = next(chunks, None)
            if chunk is None:
                break
            pending.add(pool.submit(search_chunk, search, *chunk))
        if not pending:
            return
        finished, pending = wait(pending, return_when=FIRST_COMPLETED)
        yield from (future.result() for future in finished)


def chunks_of(search: Search) -> Iterator[tuple[str, int, int]]:
    return (
        (
            version,
            first,
            max(1, search.chunk // SLOWDOWN_WITHOUT_GIL) if version.endswith("t") else search.chunk,
        )
        for first in range(search.first, search.first + search.programs, search.chunk)
        for version in search.versions
    )


def search_chunk(
    search: Search, version: str, first: int, count: int
) -> tuple[str, int, int, tuple[Finding, ...]]:
    runs = {
        allocator: run_seeds(search, version, allocator, first, count) for allocator in ALLOCATORS
    }
    return (
        version,
        first,
        count,
        (
            *(
                confirmed_failure(search, version, allocator, seed, failure)
                for allocator, run in runs.items()
                for seed, failure in run.failures.items()
            ),
            *(
                confirmed_internal_error(search, version, allocator, seed, errors)
                for allocator, run in runs.items()
                for seed, errors in run.internal_errors.items()
            ),
            *(
                confirmed_difference(search, version, seed)
                for seed, digest in runs["default"].digests.items()
                if runs["debug"].digests.get(seed, digest) != digest
            ),
        ),
    )


def run_seeds(search: Search, version: str, allocator: str, first: int, count: int) -> Run:
    if count <= 0:
        return Run({}, {}, {})
    process = launch(search, version, allocator, first, count)
    begun = [int(line.split()[1]) for line in process.lines if line.startswith("begin ")]
    ended = [line.split(maxsplit=3) for line in process.lines if line.startswith("end ")]
    complete = Run(
        {int(seed): digest for _, seed, digest, _ in ended},
        {int(seed): errors for _, seed, _, errors in ended if errors != "()"},
        {},
    )
    if process.failure is None:
        return complete
    failed = begun[-1] if begun else first
    rest = run_seeds(search, version, allocator, failed + 1, first + count - failed - 1)
    return Run(
        complete.digests | rest.digests,
        complete.internal_errors | rest.internal_errors,
        {failed: Failure(first, process.failure), **rest.failures},
    )


def confirmed_failure(
    search: Search, version: str, allocator: str, seed: int, failure: Failure
) -> Finding:
    if failure.reason.startswith(LIMITS):
        return Finding(
            "limit",
            version,
            allocator,
            seed,
            seed,
            failure.reason,
            "",
            False,
            search.minutes_used(),
        )
    repeating = next(
        (
            first
            for first in (seed, failure.first) * repetitions_of(version)
            if launch(search, version, allocator, first, seed - first + 1).failure is not None
        ),
        None,
    )
    return Finding(
        "crash",
        version,
        allocator,
        seed,
        seed if repeating is None else repeating,
        failure.reason,
        next(
            (
                place
                for _ in range(repetitions_of(version) if repeating is not None else 0)
                if (
                    place := place_of(
                        search, version, allocator, seed if repeating is None else repeating, seed
                    )
                )
                != UNKNOWN_PLACE
            ),
            UNKNOWN_PLACE,
        ),
        repeating is not None,
        search.minutes_used(),
    )


def repetitions_of(version: str) -> int:
    return REPETITIONS_OF_A_RACE if version.endswith("t") else 1


def confirmed_internal_error(
    search: Search, version: str, allocator: str, seed: int, errors: str
) -> Finding:
    return Finding(
        "SystemError",
        version,
        allocator,
        seed,
        seed,
        errors,
        errors,
        seed in run_seeds(search, version, allocator, seed, 1).internal_errors,
        search.minutes_used(),
    )


def confirmed_difference(search: Search, version: str, seed: int) -> Finding:
    first, second = (
        tuple(run_seeds(search, version, allocator, seed, 1).digests.values())
        for allocator in ALLOCATORS
    )
    return Finding(
        "difference",
        version,
        "both",
        seed,
        seed,
        f"{first} {second}",
        "",
        first != second,
        search.minutes_used(),
    )


class Process(NamedTuple):
    lines: tuple[str, ...]
    failure: str | None


def launch(
    search: Search, version: str, allocator: str, first: int, count: int, *options: str
) -> Process:
    try:
        finished = subprocess.run(
            command_of(search, version, first, count, *options),
            cwd=empty_folder(search),
            env=environment_of(allocator),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=SECONDS_PER_PROCESS,
            check=False,
        )
    except subprocess.TimeoutExpired as expired:
        return Process(lines_of(expired.stdout), "timeout")
    lines = lines_of(finished.stdout)
    timeout = next(
        (index for index, line in enumerate(lines) if line.startswith("Timeout (")), None
    )
    if finished.returncode > 0 and timeout is None:
        raise RuntimeError(f"{version} {first} {count}: {lines[-3:]}")
    return Process(
        lines,
        None
        if finished.returncode == 0 and "done" in lines[-1:]
        else "memory"
        if finished.returncode == -signal.SIGKILL
        else f"exit {finished.returncode}"
        if timeout is None
        else " ".join(("timeout", *lines[timeout + 1 : timeout + 6])),
    )


def place_of(search: Search, version: str, allocator: str, first: int, seed: int) -> str:
    command = command_of(search, version, first, seed - first + 1)
    split = command.index("2G") + 1
    try:
        with ONE_DEBUGGER:
            backtrace = subprocess.run(
                (
                    *command[:split],
                    "gdb",
                    "-batch",
                    "-nx",
                    "-ex",
                    "set sysroot /",
                    "-ex",
                    "run",
                    "-ex",
                    "bt 60",
                    "--args",
                    *command[split:],
                ),
                cwd=empty_folder(search),
                env=environment_of(allocator),
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=SECONDS_PER_PROCESS,
                check=False,
            ).stdout.decode(errors="replace")
    except subprocess.TimeoutExpired:
        return "debugger timeout"
    return summary_of(re.findall(r"^#\d+ .*", backtrace, re.MULTILINE))


def summary_of(frames: Iterable[str]) -> str:
    named = tuple(
        (match[1], match[2] or "")
        for frame in frames
        if (match := re.match(r"#\d+\s+(?:0x\w+ in )?(\S+) \(.*?(?: at (src/\S+))?$", frame))
    )
    return " < ".join(
        (
            next((name for name, _ in named if name not in ABORTING), UNKNOWN_PLACE),
            *tuple(f"{name} {line}" for name, line in named if line)[:3],
        )
    )


ABORTING: Final = frozenset(
    {
        "??",
        "raise",
        "abort",
        "__pthread_kill_implementation",
        "pthread_kill@@GLIBC_2.34",
        "__pthread_kill_internal",
        "_Py_FatalErrorFunc",
        "fatal_error",
        "fatal_error_exit",
        "_PyObject_DebugDumpAddress",
        "_PyMem_DebugCheckAddress",
    }
)


def command_of(
    search: Search, version: str, first: int, count: int, *options: str
) -> tuple[str, ...]:
    return (
        str(search.capped),
        "2G",
        interpreter_of(version),
        str(PROGRAM),
        str(search.builds / version),
        str(first),
        str(count),
        *options,
    )


@functools.cache
def interpreter_of(version: str) -> str:
    return subprocess.run(
        ("uv", "python", "find", "--managed-python", "--no-project", version),
        stdout=subprocess.PIPE,
        check=True,
        text=True,
    ).stdout.strip()


def environment_of(allocator: str) -> dict[str, str]:
    return {
        **{name: value for name, value in os.environ.items() if not name.startswith("PYTHON")},
        "PYTHONMALLOC": allocator,
        "PYTHONHASHSEED": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def empty_folder(search: Search) -> Path:
    return empty_folder_of(search.log.parent)


def empty_folder_of(parent: Path) -> Path:
    folder = parent / "empty"
    folder.mkdir(exist_ok=True)
    return folder


def lines_of(output: bytes | None) -> tuple[str, ...]:
    return tuple((output or b"").decode(errors="replace").splitlines())


def parsed() -> Search:
    parser = argparse.ArgumentParser()
    parser.add_argument("builds", type=lambda path: Path(path).resolve())
    parser.add_argument("--capped", type=Path, required=True)
    parser.add_argument("--log", type=lambda path: Path(path).resolve(), required=True)
    parser.add_argument(
        "--versions", nargs="+", default=("3.10.22", "3.12.16", "3.14.10", "3.14.10t", "3.15.2")
    )
    parser.add_argument("--first", type=int, default=0)
    parser.add_argument("--programs", type=int, default=10**9)
    parser.add_argument("--chunk", type=int, default=100)
    parser.add_argument("--minutes", type=float, default=10.0)
    parser.add_argument("--processes", type=int, default=7)
    arguments = parser.parse_args()
    return Search(
        arguments.builds,
        tuple(arguments.versions),
        arguments.first,
        arguments.programs,
        arguments.chunk,
        arguments.minutes,
        arguments.processes,
        arguments.capped,
        arguments.log,
        time.monotonic(),
    )


if __name__ == "__main__":
    main(parsed())
