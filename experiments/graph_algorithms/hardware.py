import json
import os
import struct
import sys
from ctypes import CDLL, get_errno
from pathlib import Path
from typing import NamedTuple

import graph_algorithms as c
from operations import Operation, prepared

import salix

LIBC = CDLL(None, use_errno=True)
PERF_EVENT_OPEN, RESET, ENABLE, DISABLE = 298, 0x2403, 0x2400, 0x2401
DISABLED, EXCLUDE_KERNEL, EXCLUDE_HYPERVISOR = 1 << 0, 1 << 5, 1 << 6


class Event(NamedTuple):
    kind: int
    code: int


HARDWARE, RAW = 0, 4
EVENTS = {
    "instructions": Event(HARDWARE, 1),
    "demand_fills_from_L2": Event(RAW, 0x0143),
    "demand_fills_from_L3": Event(RAW, 0x1243),
    "demand_fills_from_memory": Event(RAW, 0x4843),
    "table_walks": Event(RAW, 0xF045),
}


def main(build: str, library: str, shape: str, size: str, wanted: str) -> None:
    assert all(str(module.__file__).startswith(build) for module in (salix, c))
    work = prepared(shape, int(size), Path(library))
    counters = {name: opened(event) for name, event in EVENTS.items()}
    for name, operation in work.operations.items():
        if any(name.startswith(prefix) for prefix in wanted.split(";")):
            rounds = [
                counted(operation, counters) for _ in range(5 if work.nodes <= 200_000 else 2)
            ][1:]
            print(
                json.dumps(
                    {
                        "version": sys.version.split(" (")[0],
                        "shape": shape,
                        "nodes": work.nodes,
                        "reached": work.reached,
                        "operation": name,
                        **{
                            event: [
                                min(each[event] for each in rounds),
                                max(each[event] for each in rounds),
                            ]
                            for event in EVENTS
                        },
                    }
                ),
                flush=True,
            )


def opened(event: Event) -> int:
    counter = int(
        LIBC.syscall(
            PERF_EVENT_OPEN,
            struct.pack(
                "IIQQQQQ",
                event.kind,
                128,
                event.code,
                0,
                0,
                0,
                DISABLED | EXCLUDE_KERNEL | EXCLUDE_HYPERVISOR,
            ).ljust(128, b"\0"),
            0,
            -1,
            -1,
            0,
        )
    )
    if counter < 0:
        raise OSError(get_errno(), os.strerror(get_errno()))

    return counter


def counted(operation: Operation, counters: dict[str, int]) -> dict[str, int]:
    for counter in counters.values():
        LIBC.ioctl(counter, RESET, 0)
    for counter in counters.values():
        LIBC.ioctl(counter, ENABLE, 0)
    operation()
    for counter in counters.values():
        LIBC.ioctl(counter, DISABLE, 0)

    return {
        name: int.from_bytes(os.read(counter, 8), "little") for name, counter in counters.items()
    }


if __name__ == "__main__":
    main(*sys.argv[1:6])
