import sys
from abc import ABCMeta
from collections.abc import Callable
from typing import Generic, TypeVar

import salix
from salix import Struct, set_field

T = TypeVar("T")
ASKED: list[None] = []


class Asked:
    def __hash__(self) -> int:
        ASKED.append(None)

        return 7


class Plain(Struct):
    field: object


class NoNewField(Plain):
    pass


class OneMoreField(Plain):
    other: object = None


class SubclassWithItsHash(Plain):
    def __hash__(self) -> int:
        return super().__hash__()


class BelowItsHash(SubclassWithItsHash):
    other: object = None


class ItsHash(Struct):
    field: object

    def __hash__(self) -> int:
        return hash((self.field,))


class ItsEqual(Struct):  # noqa: PLW1641
    field: object

    def __eq__(self, other: object) -> bool:
        return self is other


class SubclassWithItsEqual(Plain):  # noqa: PLW1641
    def __eq__(self, other: object) -> bool:
        return self is other


class ItsEqualAndStructHash(Struct):
    field: object

    def __eq__(self, other: object) -> bool:
        return self is other

    __hash__ = Struct.__hash__


class Writable(Struct, frozen=False):
    field: object


class WritableWithStructHash(Struct, frozen=False):
    field: object
    __hash__ = Struct.__hash__


class ByIdentity(Struct, eq=False):
    field: object


class NoFields(Struct):
    pass


class FieldsBelowNoFields(NoFields):
    field: object


class Ordered(Struct, order=True):
    field: object


class WithWeakReferences(Struct, weakref=True):
    field: object


class OfGeneric(Struct, Generic[T]):
    field: T


class OnException(Exception, Struct):
    field: object


class OnOSError(OSError, Struct):
    field: object

    def __init__(self, field: object) -> None:
        super().__init__(field)
        set_field(self, "field", field)


class OnDictionary(dict[object, object], Struct):
    field: object

    def __init__(self, field: object) -> None:
        super().__init__()
        set_field(self, "field", field)


class AbstractMeta(ABCMeta, type(Struct)):  # type: ignore[misc]
    pass


class OnAbstract(Struct, metaclass=AbstractMeta):
    field: object


class WithDictionary:
    pass


class OnPlainPython(WithDictionary, Struct):
    field: object


class TwoBases(NoNewField, NoFields):
    other: object = None


CLASSES: tuple[tuple[str, Callable[..., object]], ...] = (
    ("a plain one", Plain),
    ("subclass, no new field", NoNewField),
    ("subclass, one more field", OneMoreField),
    ("subclass with its own __hash__ that calls super", SubclassWithItsHash),
    ("subclass of that one, one more field", BelowItsHash),
    ("its own __hash__", ItsHash),
    ("its own __eq__", ItsEqual),
    ("subclass with its own __eq__", SubclassWithItsEqual),
    ("its own __eq__, and Struct's __hash__", ItsEqualAndStructHash),
    ("frozen=False", Writable),
    ("frozen=False, and Struct's __hash__", WritableWithStructHash),
    ("eq=False", ByIdentity),
    ("no fields", NoFields),
    ("fields below a class with none", FieldsBelowNoFields),
    ("order=True", Ordered),
    ("weakref=True", WithWeakReferences),
    ("Generic", OfGeneric),
    ("on Exception", OnException),
    ("on OSError", OnOSError),
    ("on dict", OnDictionary),
    ("with ABCMeta", OnAbstract),
    ("on a Python class with a __dict__", OnPlainPython),
    ("two Struct bases", TwoBases),
)


def times_asked(make: Callable[..., object]) -> str:
    ASKED.clear()
    item = make() if make is NoFields else make(Asked())
    try:
        hash(item), hash(item), hash(item)
    except TypeError as refused:
        return str(refused)

    return {0: "never asks a field", 1: "REMEMBERS", 3: "asks each time"}[len(ASKED)]


def main(build: str) -> None:
    assert salix.__file__ is not None and salix.__file__.startswith(build)
    for name, make in CLASSES:
        print(f"{name:48} {make.__basicsize__:4}  {times_asked(make)}")  # type: ignore[attr-defined]


if __name__ == "__main__":
    main(sys.argv[1])
