import copy
import gc
import operator
import tracemalloc
from collections.abc import Callable, Iterable
from functools import partial
from typing import Any, NamedTuple

from salix import Struct

PAYLOAD_SIZE = 1 << 20


class Release:
    def __init__(self) -> None:
        self.let_go: list[Callable[[], None]] = []
        self.kept: list[bool] = []

    def __call__(self) -> None:
        if self.let_go:
            self.let_go.pop()()
            gc.collect()
            self.kept.append(tracemalloc.get_traced_memory()[0] > PAYLOAD_SIZE)


release = Release()


class ReleasesWhenHashed(type):
    def __hash__(cls) -> int:
        release()
        return type.__hash__(cls)


class ReleasesWhenCompared:
    def __init__(self, hashed: int) -> None:
        self.hashed = hashed

    def __hash__(self) -> int:
        return self.hashed

    def __eq__(self, other: object) -> bool:
        del self, other
        release()
        return False


class Current(Struct, frozen=False):
    first: object


class Nested(Struct):
    payload: bytes


class Instance:
    def __init__(self, payload: bytes = b"") -> None:
        self.payload = payload


class InstanceOfAHashedClass(Instance, metaclass=ReleasesWhenHashed):
    pass


class Metaclass(type):
    pass


class Prepared(NamedTuple):
    original: Struct
    let_go: Callable[[], None]
    memo: dict[Any, object]


def payload() -> bytes:
    return bytes(PAYLOAD_SIZE)


def empty_every_field() -> None:
    for found in gc.get_objects():
        if type(found) is Current:
            found.first = None


def contents(container: object) -> Iterable[object]:
    match container:
        case dict():
            return (*container.keys(), *container.values())
        case list() | set():
            return tuple(container)
        case _:
            return ()


def empty_every_container() -> None:
    for found in gc.get_objects():
        if any(type(held) in (Instance, InstanceOfAHashedClass) for held in contents(found)):
            found.clear()


def change_the_class() -> None:
    for found in gc.get_objects():
        if type(found).__name__ == "Before":
            found.__class__ = Instance


def look_up_first(table: dict[Any, object], hashed: int) -> None:
    entries = dict(table)
    table.clear()
    table[ReleasesWhenCompared(hashed)] = None
    table.update(entries)


def with_a_colliding_class(value: object) -> Prepared:
    look_up_first(getattr(copy, "_deepcopy_dispatch"), hash(type(value)))  # noqa: B009

    return Prepared(Current(value), empty_every_field, {})


def with_a_class_that_changes() -> Prepared:
    return with_a_colliding_class(type("Before", (), {"payload": payload()})())._replace(let_go=change_the_class)


def with_a_colliding_memo(value: object) -> Prepared:
    return Prepared(Current(value), empty_every_field, {ReleasesWhenCompared(hash(id(value))): None})


def with_a_replaced_deepcopy() -> Prepared:
    setattr(copy, "deepcopy", operator.eq)  # noqa: B010
    value = ReleasesWhenCompared(1)
    setattr(value, "payload", payload())  # noqa: B010

    return Prepared(Current(value), empty_every_field, {})


def with_a_replaced_base(hook: str) -> Prepared:
    before = type("Before", (), {"__slots__": (), "payload": payload()})
    after = type("After", (), {"__slots__": ()})
    replaced = type("Replaced", (before,), {"__slots__": (), ReleasesWhenCompared(hash(hook)): None})  # type: ignore[dict-item]

    class WithAReplacedBase(Struct, replaced, frozen=False):  # type: ignore[misc, valid-type]
        first: object

    return Prepared(WithAReplacedBase(1), partial(setattr, replaced, "__bases__", (after,)), {})


ROUTES: dict[str, Callable[[], Prepared]] = {
    "hash of a metaclass": lambda: Prepared(Current(InstanceOfAHashedClass(payload())), empty_every_field, {}),
    "dispatch of a list": lambda: with_a_colliding_class([payload()]),
    "dispatch of a bytearray": lambda: with_a_colliding_class(bytearray(PAYLOAD_SIZE)),
    "dispatch of a Struct": lambda: with_a_colliding_class(Nested(payload())),
    "dispatch of a class that changes": with_a_class_that_changes,
    "memo of a list": lambda: with_a_colliding_memo([payload()]),
    "memo of a class": lambda: with_a_colliding_memo(Metaclass("Held", (), {"payload": payload()})),
    "replaced deepcopy": with_a_replaced_deepcopy,
    "list": lambda: Prepared(Current([InstanceOfAHashedClass(payload())]), empty_every_container, {}),
    "set": lambda: Prepared(Current({InstanceOfAHashedClass(payload())}), empty_every_container, {}),
    "key of a dict": lambda: Prepared(Current({InstanceOfAHashedClass(payload()): 1}), empty_every_container, {}),
    "entry of a dict": lambda: Prepared(Current({InstanceOfAHashedClass(): Instance(payload())}), empty_every_container, {}),
    "base replaced before __copy__": lambda: with_a_replaced_base("__copy__"),
    "base replaced before __deepcopy__": lambda: with_a_replaced_base("__deepcopy__"),
}


def copy_of_a_default(prepared: Prepared) -> Callable[[], object]:
    class Outer(Struct):
        held: object = prepared.original

    return Outer


CALLS: dict[str, Callable[[Prepared], Callable[[], object]]] = {
    "__copy__": lambda prepared: prepared.original.__copy__,
    "copy.copy": lambda prepared: partial(copy.copy, prepared.original),
    "__deepcopy__": lambda prepared: partial(prepared.original.__deepcopy__, prepared.memo),
    "copy.deepcopy": lambda prepared: partial(copy.deepcopy, prepared.original, prepared.memo),
    "default": copy_of_a_default,
}


def print_whether_the_value_was_kept(route: str, call: str) -> None:
    tracemalloc.start()
    prepared = ROUTES[route]()
    copied = CALLS[call](prepared)
    release.let_go.append(prepared.let_go)
    copied()
    del prepared, copied
    gc.collect()
    print(*release.kept)
