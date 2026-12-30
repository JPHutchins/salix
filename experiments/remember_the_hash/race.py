import sys
import time
from threading import Event, Thread

import salix
from salix import Struct, set_field


class Pair(Struct):
    first: object
    second: object


def hash_until(stop: Event, item: Pair) -> None:
    while not stop.is_set():
        hash(item)


def stale_after_a_write(item: Pair, value: int) -> bool:
    set_field(item, "first", value)

    return hash(item) != hash(Pair(value, item.second))


def main(build: str, seconds: float) -> None:
    assert salix.__file__ is not None and salix.__file__.startswith(build)
    assert not getattr(sys, "_is_gil_enabled", lambda: True)()
    stop, item, ends = Event(), Pair(0, "second"), time.monotonic() + seconds
    reader = Thread(target=hash_until, args=(stop, item))
    reader.start()
    writes = stale = 0
    while time.monotonic() < ends:
        stale += stale_after_a_write(item, writes + 1000)
        writes += 1
    stop.set()
    reader.join()
    print(f"{build.split('/')[-2]}: {stale} stale hashes after {writes} writes")


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]))
