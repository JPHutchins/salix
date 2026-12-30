"""Run a command and count the user-space instructions of it and its threads."""

import ctypes
import os
import struct
import subprocess
import sys
from collections.abc import Sequence

SYS_PERF_EVENT_OPEN = 298
HARDWARE, INSTRUCTIONS, ATTRIBUTE_SIZE = 0, 1, 128
DISABLED, INHERIT, EXCLUDE_KERNEL, EXCLUDE_HYPERVISOR, ENABLE_ON_EXEC = (
    1 << 0,
    1 << 1,
    1 << 5,
    1 << 6,
    1 << 12,
)


def instructions(command: Sequence[str]) -> int:
    libc = ctypes.CDLL(None, use_errno=True)
    attribute = struct.pack(
        "IIQQQQQ",
        HARDWARE,
        ATTRIBUTE_SIZE,
        INSTRUCTIONS,
        0,
        0,
        0,
        DISABLED | INHERIT | EXCLUDE_KERNEL | EXCLUDE_HYPERVISOR | ENABLE_ON_EXEC,
    ).ljust(ATTRIBUTE_SIZE, b"\0")
    counter = libc.syscall(SYS_PERF_EVENT_OPEN, attribute, 0, -1, -1, 0)
    if counter < 0:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    subprocess.run(command, check=True)
    return int.from_bytes(os.read(counter, 8), "little")


if __name__ == "__main__":
    print(f"{instructions(sys.argv[1:])} instructions", file=sys.stderr)
