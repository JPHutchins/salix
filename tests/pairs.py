import sys
from collections.abc import Iterator, Mapping
from dataclasses import InitVar

from salix import Struct, set_field


class LyingItems(Mapping[str, object]):
    def __init__(self, items_result: object) -> None:
        self._items_result = items_result

    def __getitem__(self, key: str) -> object:
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def __len__(self) -> int:
        return 1

    def items(self) -> object:  # type: ignore[override]
        return self._items_result


class Plain(Struct):
    x: object
    y: object


class WithInitVar(Struct):
    x: object
    y: InitVar[object]

    def __post_init__(self, y: object) -> None:
        assert y == 2


class Failure(Struct, Exception):
    x: object
    y: object


class OwnInit(Struct):
    x: object
    y: object

    def __init__(self, x: object, y: object) -> None:
        set_field(self, "x", x)
        set_field(self, "y", y)


class OwnInitFailure(Struct, Exception):
    x: object
    y: object

    def __init__(self, x: object, y: object) -> None:
        set_field(self, "x", x)
        set_field(self, "y", y)


if sys.version_info >= (3, 11):
    from builtins import ExceptionGroup

    class Group(Struct, ExceptionGroup):
        x: object
        y: object

    class OwnInitGroup(Struct, ExceptionGroup):
        x: object
        y: object

        def __init__(self, x: object, y: object) -> None: ...

    GROUPS: tuple[type[Struct], ...] = (Group,)
    OWN_INIT_GROUPS: tuple[type[Struct], ...] = (OwnInitGroup,)
else:
    GROUPS: tuple[type[Struct], ...] = ()
    OWN_INIT_GROUPS: tuple[type[Struct], ...] = ()

NAMED_WITHOUT_USER_CODE: tuple[type[Struct], ...] = (Plain, WithInitVar, Failure, *GROUPS)
NAMED_WITH_USER_CODE: tuple[type[Struct], ...] = (OwnInit, OwnInitFailure, *OWN_INIT_GROUPS)
