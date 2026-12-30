import gc
import sys
import tracemalloc
from collections import Counter
from collections.abc import Callable, Sequence
from itertools import pairwise
from typing import Any

import salix
from salix import Struct

COUNT = 50_000


struct_type: Any = type(Struct)


def struct_of(fields: int, frozen: bool) -> Any:
    return struct_type(
        f"Of{fields}",
        (Struct,),
        {"__annotations__": {f"f{index}": object for index in range(fields)}},
        frozen=frozen,
        weakref=fields == 0,
    )


def allocated_each(make: Callable[..., object], values: Sequence[object]) -> float:
    kept: list[object] = [None] * COUNT
    tracemalloc.start()
    before = tracemalloc.get_traced_memory()[0]
    for index in range(COUNT):
        kept[index] = make(*values)
    after = tracemalloc.get_traced_memory()[0]
    tracemalloc.stop()

    return (after - before) / COUNT


def apart(make: Callable[..., object], values: Sequence[object]) -> int:
    addresses = sorted(map(id, [make(*values) for _ in range(COUNT)]))

    return Counter(after - before for before, after in pairwise(addresses)).most_common(1)[0][0]


def main(build: str, frozen: bool, fields: int) -> None:
    assert salix.__file__ is not None and salix.__file__.startswith(build)
    gc.disable()
    make, values = struct_of(fields, frozen), [None] * fields
    print(
        sys.version.split()[0] + ("t" if "free-threading" in sys.version else ""),
        build.split("/")[-2],
        "frozen" if frozen else "writable",
        fields,
        sys.getsizeof(make(*values)),
        f"{allocated_each(make, values):.1f}",
        apart(make, values),
    )


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] == "frozen", int(sys.argv[3]))
