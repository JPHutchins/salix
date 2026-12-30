import gc
import sys
import time
from collections.abc import Iterator
from threading import Barrier, Thread
from typing import Any

from operations import KINDS, Operation, hashed, made, operations

import salix

WANTED = (
    "empty loop",
    "construct",
    "free",
    "first hash",
    "later hash",
    "set of new objects",
    "find the same object",
    "find an equal new object",
    "hash a pair again",
    "copy.copy",
    "count_by 8, keyed by them",
    "group_by 8, keyed by them",
    "reachable, 10 of them",
)


def nanoseconds(operation: Operation) -> float:
    argument = operation.prepare()
    began = time.perf_counter_ns()
    operation.run(argument)

    return (time.perf_counter_ns() - began) / operation.times


def for_seconds(seconds: float) -> Iterator[None]:
    ends = time.monotonic() + seconds
    yield
    while time.monotonic() < ends:
        yield


def hash_many(start: Barrier, item: Any, times: int) -> None:
    start.wait()
    for _ in range(times):
        hash(item)


def million_hashes_a_second(items: list[Any], times: int) -> float:
    start = Barrier(len(items) + 1)
    threads = [Thread(target=hash_many, args=(start, item, times)) for item in items]
    for thread in threads:
        thread.start()
    start.wait()
    began = time.perf_counter()
    for thread in threads:
        thread.join()

    return len(items) * times / (time.perf_counter() - began) / 1e6


def main(build: str, seconds: float, most_threads: int, times: int) -> None:
    assert salix.__file__ is not None and salix.__file__.startswith(build)
    gc.disable()
    label = "/".join(build.split("/")[-2:])

    for kind in ("struct", "namedtuple"):
        for fields in (1, 3, 10, 30):
            for operation in operations(kind, fields):
                if operation.name in WANTED:
                    best = min(nanoseconds(operation) for _ in for_seconds(seconds))
                    print(label, kind, fields, operation.name, f"{best:.1f} ns", sep="\t")

        for threads in (1, 2, 4, 8, 16, 32):
            if threads <= most_threads:
                for name, items in (
                    ("one object for all", hashed(made(KINDS[kind](3), 3, 1)) * threads),
                    ("an object for each", hashed(made(KINDS[kind](3), 3, threads))),
                ):
                    rate = max(million_hashes_a_second(items, times) for _ in for_seconds(seconds))
                    print(label, kind, 3, f"{threads} threads, {name}", f"{rate:.1f} M/s", sep="\t")


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
