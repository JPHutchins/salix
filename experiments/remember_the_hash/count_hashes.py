import atexit
import gc
import runpy
import sys
from collections.abc import Iterator
from itertools import groupby
from pathlib import Path
from typing import Any

import salix
from salix import Struct


def below(cls: type[Any]) -> Iterator[type[Any]]:
    for subclass in cls.__subclasses__():
        yield subclass
        yield from below(subclass)


def hash_of(cls: type) -> str:
    return next(base for base in cls.__mro__ if "__hash__" in vars(base)).__name__


def row(classes: list[type[Any]]) -> str:
    counts = [cls._struct_hash_counts_ for cls in classes]

    return (
        f"{sum(asked for asked, _ in counts):12,} hashes, {sum(again for _, again in counts):12,} of them later ones,"
        f" {len(classes):5} classes, {len(classes[0]._struct_fields_)} fields,"
        f" __hash__ of {hash_of(classes[0])}, {classes[0].__module__}.{classes[0].__qualname__}"
    )


def report() -> None:
    classes = sorted(dict.fromkeys(below(Struct)), key=named)
    for _, same in groupby(classes, named):
        print(row([*same]), file=sys.stderr)


def named(cls: type) -> tuple[str, str]:
    return cls.__module__, cls.__qualname__


def main(build: str, script: str) -> None:
    assert salix.__file__ is not None and salix.__file__.startswith(build)
    atexit.register(report)
    gc.disable()
    sys.path.insert(0, str(Path(script).parent))
    sys.argv[:] = sys.argv[2:]
    runpy.run_path(script, run_name="__main__")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
