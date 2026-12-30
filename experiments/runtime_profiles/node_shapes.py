"""Count the building of a parser node and of a source location as a frozen dataclass, a plain class and a Struct."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import NamedTuple

from salix import Struct

from counter import per_call


class Token(NamedTuple):
    start: int
    end: int


@dataclass(frozen=True, kw_only=True, repr=False)
class FrozenField:
    loc: object = None
    alias: object = None
    name: object
    arguments: tuple[object, ...] = ()
    directives: tuple[object, ...] = ()
    selection_set: object = None


@dataclass(kw_only=True, repr=False, slots=True)
class PlainField:
    loc: object = None
    alias: object = None
    name: object
    arguments: tuple[object, ...] = ()
    directives: tuple[object, ...] = ()
    selection_set: object = None


class StructField(Struct, kw_only=True):
    name: object
    loc: object = None
    alias: object = None
    arguments: tuple[object, ...] = ()
    directives: tuple[object, ...] = ()
    selection_set: object = None


class PlainLocation:
    __slots__ = ("end", "end_token", "source", "start", "start_token")

    def __init__(self, start_token: Token, end_token: Token, source: object) -> None:
        self.start = start_token.start
        self.end = end_token.end
        self.start_token = start_token
        self.end_token = end_token
        self.source = source


class StructLocation(Struct):
    start: int
    end: int
    start_token: Token
    end_token: Token
    source: object


def shapes(
    first: Token, last: Token, value: object
) -> Mapping[str, Callable[[], object]]:
    def field(make: Callable[..., object]) -> Callable[[], object]:
        return lambda: make(
            alias=None,
            name=value,
            arguments=(),
            directives=(),
            selection_set=value,
            loc=value,
        )

    return {
        "node, frozen dataclass, as today": field(FrozenField),
        "node, writable slotted dataclass": field(PlainField),
        "node, Struct": field(StructField),
        "location, as today": lambda: PlainLocation(first, last, value),
        "location, Struct": lambda: StructLocation(
            first.start, last.end, first, last, value
        ),
    }


if __name__ == "__main__":
    print(
        "\n".join(
            f"{per_call(call):8.0f}  {name}"
            for name, call in shapes(Token(1, 2), Token(3, 4), object()).items()
        )
    )
