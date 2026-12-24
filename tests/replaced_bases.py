import gc
import inspect
import warnings
import weakref
from collections.abc import Callable
from typing import Any, NamedTuple

from salix import Struct

OTHER_SETTER = {"__setattr__": "__delattr__", "__delattr__": "__setattr__"}


class ReplacesTheBasesWhenCompared:
    def __init__(self, name: str) -> None:
        self.hashed = hash(name)
        self.replace_the_bases: list[Callable[[], bool]] = []
        self.old_base_was_held: list[bool] = []

    def __hash__(self) -> int:
        return self.hashed

    def __eq__(self, other: object) -> bool:
        del other

        if self.replace_the_bases:
            self.old_base_was_held.append(self.replace_the_bases.pop()())

        return False


class Prepared(NamedTuple):
    key: ReplacesTheBasesWhenCompared
    base: type
    replace_the_bases: Callable[[], bool]


def print_whether_a_signature_holds_the_bases() -> None:
    prepared = base_with_a_key_like("__signature__")
    built: Any = type(Struct)("Built", (prepared.base, Struct), {"__annotations__": {"x": int}})
    prepared.key.replace_the_bases.append(prepared.replace_the_bases)
    print(built.__signature__, prepared.key.old_base_was_held)


def print_whether_a_class_build_holds_the_bases(setter: str) -> None:
    prepared = base_with_a_key_like(setter)
    sets_for_itself = type("SetsForItself", (prepared.base,), {"__slots__": (), OTHER_SETTER[setter]: refuse})
    prepared.key.replace_the_bases.append(prepared.replace_the_bases)
    built = type(Struct)("Built", (sets_for_itself, Struct), {"__annotations__": {"x": int}})
    print(built(1), prepared.key.old_base_was_held)


def print_whether_a_signature_read_from_an_instance_holds_its_class() -> None:
    first, second = [mutable_class()], mutable_class()
    source = first[0](1)
    old_class = weakref.ref(first[0])
    held: list[bool] = []

    class ChangesTheClass(inspect.Parameter):
        def __init__(self, *given: Any, **named: Any) -> None:
            source.__class__ = second
            first.clear()
            gc.collect()
            held.append(old_class() is not None)
            super().__init__(*given, **named)

    inspect.Parameter = ChangesTheClass  # type: ignore[misc]
    print(source.__signature__, held)


def refuse(self: object, *given: object) -> None:
    raise AttributeError(given)


def base_with_a_key_like(name: str) -> Prepared:
    warnings.simplefilter("ignore", RuntimeWarning)
    key = ReplacesTheBasesWhenCompared(name)
    before = type("Before", (), {"__slots__": ()})
    after = type("After", (), {"__slots__": ()})
    namespace: dict[Any, object] = {"__slots__": (), key: None}
    base: Any = type("Base", (before,), namespace)
    old_base = weakref.ref(before)

    def replace_the_bases() -> bool:
        base.__bases__ = (after,)
        gc.collect()

        return old_base() is not None

    return Prepared(key, base, replace_the_bases)


def mutable_class() -> Any:
    return type(Struct)("Built", (Struct,), {"__annotations__": {"x": int}}, frozen=False)
