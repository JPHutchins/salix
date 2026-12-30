import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

import salix
from salix import Struct

ASKED: list[None] = []


class Asked:
    def __hash__(self) -> int:
        ASKED.append(None)

        return 7


class Changing:
    def __hash__(self) -> int:
        ASKED.append(None)

        return len(ASKED)


class AsStruct(Struct):
    field: object


class AsNamedTuple(NamedTuple):
    field: object


@dataclass(frozen=True)
class AsDataclass:
    field: object


KINDS: dict[str, Callable[[object], object]] = {
    "Struct": AsStruct,
    "NamedTuple": AsNamedTuple,
    "dataclass": AsDataclass,
}


def times_asked(make: Callable[[object], object]) -> int:
    ASKED.clear()
    item = make(Asked())
    hash(item), hash(item), hash(item)

    return len(ASKED)


def times_asked_by_a_dict(make: Callable[[object], object]) -> int:
    ASKED.clear()
    item = make(Asked())
    found = {item: 1}
    found[item], found[item]

    return len(ASKED)


def follows_a_changing_field(make: Callable[[object], object]) -> bool:
    ASKED.clear()
    item = make(Changing())

    return hash(item) != hash(item)


def main(build: str) -> None:
    assert salix.__file__ is not None and salix.__file__.startswith(build)
    for name, make in KINDS.items():
        print(
            f"{sys.version.split()[0]:9} {name:11} asked {times_asked(make)} times by 3 hashes,"
            f" {times_asked_by_a_dict(make)} by a dict and 2 lookups,"
            f" follows a field whose hash changes: {follows_a_changing_field(make)}"
        )


if __name__ == "__main__":
    main(sys.argv[1])
