"""Time interleaved runs of one command under several module paths, by their user CPU seconds."""

import os
import subprocess
import sys
from collections.abc import Mapping, Sequence


def seconds(command: Sequence[str], environment: Mapping[str, str]) -> float:
    before = os.times().children_user
    subprocess.run(
        command,
        env=environment,
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return os.times().children_user - before


def main(rounds: int, paths: Sequence[str], command: Sequence[str]) -> None:
    runs = tuple(
        tuple(seconds(command, {**os.environ, "PYTHONPATH": path}) for path in paths)
        for _ in range(rounds)
    )
    print("load average", os.getloadavg())
    for path, times in zip(paths, zip(*runs, strict=True), strict=True):
        print(
            f"{os.path.basename(path):18} least {min(times):.2f} s  all {' '.join(f'{time:.2f}' for time in times)}  gain {min(times_[0] for times_ in runs) / min(times):.2f}"
        )


if __name__ == "__main__":
    main(int(sys.argv[1]), sys.argv[2].split(","), sys.argv[3:])
