"""Time the Inform 7 compiler, a program in C, on games that TextWorld made."""

import os
import sys
from pathlib import Path

from textworld.generator import make_game

from textworld_run import compiled, options


def main(folder: Path, sizes: tuple[tuple[int, int, int], ...]) -> None:
    for size in sizes:
        game = make_game(options(*size))
        before = os.times()
        compiled(game, folder / "timed.z8")
        after = os.times()
        print(
            f"{size}: compilers {after.children_user - before.children_user:.2f} s, this process {after.user - before.user:.2f} s"
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]), ((20, 50, 5), (34, 120, 10)))
