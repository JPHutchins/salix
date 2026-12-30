"""Count the user-space instructions of calls inside a running interpreter."""

import ctypes
import os
import struct
from collections.abc import Callable

SYS_PERF_EVENT_OPEN = 298
ATTRIBUTE_SIZE = 128
EXCLUDE_KERNEL, EXCLUDE_HYPERVISOR = 1 << 5, 1 << 6


def open_counter() -> int:
    return int(
        ctypes.CDLL(None, use_errno=True).syscall(
            SYS_PERF_EVENT_OPEN,
            struct.pack(
                "IIQQQQQ",
                0,
                ATTRIBUTE_SIZE,
                1,
                0,
                0,
                0,
                EXCLUDE_KERNEL | EXCLUDE_HYPERVISOR,
            ).ljust(ATTRIBUTE_SIZE, b"\0"),
            0,
            -1,
            -1,
            0,
        )
    )


COUNTER = open_counter()


def spent(work: Callable[[], object]) -> int:
    before = os.read(COUNTER, 8)
    work()
    return int.from_bytes(os.read(COUNTER, 8), "little") - int.from_bytes(
        before, "little"
    )


def loop(call: Callable[[], object], times: int) -> None:
    for _ in range(times):
        call()


def per_call(call: Callable[[], object], times: int = 20_000) -> float:
    loop(call, times)
    return (
        min(spent(lambda: loop(call, times)) for _ in range(3))
        - min(spent(lambda: loop(lambda: None, times)) for _ in range(3))
    ) / times
