import copyreg
import gc
from collections.abc import Callable
from functools import partial
from typing import Any, NamedTuple
from weakref import ref

from salix import Struct, set_field


class Abandonment:
    def __init__(self) -> None:
        self.abandoned: Callable[[], type | None] = lambda: None
        self.successor: type = Struct
        self.lived_on: list[bool] = []

    def expect(self, instance: Struct, successor: type) -> None:
        self.abandoned = ref(type(instance))
        self.successor = successor

    def instances(self) -> list[Struct]:
        return [found for found in gc.get_objects() if type(found) is self.abandoned() and isinstance(found, Struct)]

    def swap(self) -> None:
        for instance in self.instances():
            object.__setattr__(instance, "__class__", self.successor)
        self.successor = Struct

    def __call__(self) -> None:
        if self.abandoned() is not None and self.lived_on == []:
            self.swap()
            gc.collect()
            self.lived_on.append(self.abandoned() is not None)


abandon = Abandonment()


class AbandonsWhenCopied:
    def __deepcopy__(self, memo: dict[int, object]) -> object:
        abandon()
        return AbandonsWhenCopied()


class AbandonsWhenReleased:
    def __deepcopy__(self, memo: dict[int, object]) -> object:
        for instance in abandon.instances():
            if id(instance) in memo:
                set_field(instance, "first", None)
        return None

    def __del__(self) -> None:
        abandon()


class KeepsNothingAlive:
    def append(self, original: object) -> None:
        pass


class AbandonsWhenCompared:
    def __init__(self, hashed: int, abandonment: Abandonment = abandon) -> None:
        self.hashed = hashed
        self.abandonment = abandonment

    def __hash__(self) -> int:
        return self.hashed

    def __eq__(self, other: object) -> bool:
        self.abandonment()
        return False


class AbandonsWhenComparedAgain(AbandonsWhenCompared):
    def __init__(self, hashed: int, abandonment: Abandonment, comparisons_before: int) -> None:
        super().__init__(hashed, abandonment)
        self.comparisons_before = comparisons_before

    __hash__ = AbandonsWhenCompared.__hash__

    def __eq__(self, other: object) -> bool:
        del other
        self.comparisons_before -= 1
        if self.comparisons_before < 0:
            self.abandonment()
        return False


class AbandonsWhenLookedUp:
    def __get__(self, instance: object, owner: type | None = None) -> object:
        del owner
        abandon()
        raise AttributeError("abandoned")


class AbandonsWhenTested:
    def __bool__(self) -> bool:
        copyreg.dispatch_table.pop(abandon.abandoned(), None)  # type: ignore[arg-type]
        abandon()
        return False


class WithASlot:
    __slots__ = ("extra",)

    extra: object


class WithADictionary:
    noted: object


class WithHooks:
    __slots__ = ()
    __copy__ = AbandonsWhenLookedUp()
    __deepcopy__ = AbandonsWhenLookedUp()


class WithAReduction:
    __slots__ = ()
    __reduce_ex__ = AbandonsWhenLookedUp()  # type: ignore[assignment]


def base_with_a_key_that_collides() -> type:
    return type(
        "WithAKeyThatCollides",
        (),
        {"__slots__": (), AbandonsWhenCompared(hash("__deepcopy__")): None},  # type: ignore[dict-item]
    )


def current_and_successor(before: tuple[type, ...] = (), after: tuple[type, ...] = ()) -> tuple[type, type]:
    def declared(*fields: str) -> type:
        return type(Struct)(  # type: ignore[misc, no-any-return]
            "Current",
            (*before, Struct, *after),
            {"__annotations__": dict.fromkeys(fields, object), "__module__": __name__},
            frozen=False,
        )

    return declared("first", "second"), declared("second", "first")


class Prepared(NamedTuple):
    original: Struct
    successor: type
    memo: dict[Any, object]


def with_a_field(first: object = 1, before: tuple[type, ...] = (), after: tuple[type, ...] = ()) -> Prepared:
    current, successor = current_and_successor(before, after)

    return Prepared(current(first, 2), successor, {})


def with_an_attribute(base: type, name: str, value: object) -> Prepared:
    prepared = with_a_field(before=(base,))
    setattr(prepared.original, name, value)

    return prepared


def with_a_falsy_copier() -> Prepared:
    prepared = with_a_field()
    copyreg.dispatch_table[type(prepared.original)] = AbandonsWhenTested()  # type: ignore[assignment]

    return prepared


def with_a_memo_that_compares() -> Prepared:
    prepared = with_a_field([1])
    first = getattr(prepared.original, "first")  # noqa: B009

    return prepared._replace(memo={AbandonsWhenCompared(id(first)): None})


def with_a_memo_that_keeps_nothing_alive() -> Prepared:
    memo: dict[Any, object] = {}
    memo[id(memo)] = KeepsNothingAlive()

    return with_a_field(AbandonsWhenReleased())._replace(memo=memo)


def abandon_in_the_first_full_collection(phase: str, info: dict[str, int]) -> None:
    if phase == "start" and info["generation"] == 2:
        gc.set_threshold(0)
        abandon.swap()


def make_the_next_collection_a_full_one() -> None:
    gc.collect()
    survivors: list[list[object]] = [[] for _ in gc.get_objects()]
    gc.collect(1)
    gc.collect(1)
    survivors.clear()


ROUTES: dict[str, Callable[[], Prepared]] = {
    "field": lambda: with_a_field(AbandonsWhenCopied()),
    "slot of a base": lambda: with_an_attribute(WithASlot, "extra", AbandonsWhenCopied()),
    "instance dictionary": lambda: with_an_attribute(WithADictionary, "noted", AbandonsWhenCopied()),
    "args of an exception": lambda: with_an_attribute(Exception, "args", (AbandonsWhenCopied(),)),
    "hook on a base": lambda: with_a_field(after=(WithHooks,)),
    "key of a base": lambda: with_a_field(after=(base_with_a_key_that_collides(),)),
    "reduction": lambda: with_a_field(before=(WithAReduction,)),
    "copyreg": with_a_falsy_copier,
    "memo": with_a_memo_that_compares,
    "finalizer": with_a_memo_that_keeps_nothing_alive,
}


def shallow_copy(prepared: Prepared) -> Callable[[], object]:
    return prepared.original.__copy__


def deep_copy(prepared: Prepared) -> Callable[[], object]:
    return partial(prepared.original.__deepcopy__, prepared.memo)


def copy_of_a_default(prepared: Prepared) -> Callable[[], object]:
    class Outer(Struct):
        held: object = prepared.original

    return Outer


CALLS: dict[str, Callable[[Prepared], Callable[[], object]]] = {
    "copy": shallow_copy,
    "deepcopy": deep_copy,
    "default": copy_of_a_default,
}


def print_whether_the_class_lived_on(route: str, call: str) -> None:
    prepared = ROUTES[route]()
    copied = CALLS[call](prepared)
    abandon.expect(prepared.original, prepared.successor)
    copied()
    print(*abandon.lived_on, type(prepared.original) is prepared.successor)


def print_whether_a_default_that_changes_twice_is_copied_as_its_first_class() -> None:
    base = base_with_a_key_that_collides()
    prepared = with_a_field(after=(base,))
    copied = copy_of_a_default(prepared)
    first = type(prepared.original)
    abandon.expect(prepared.original, prepared.successor)
    abandon_again = Abandonment()
    abandon_again.abandoned = ref(prepared.successor)
    abandon_again.successor = with_a_field(after=(base,)).successor
    copyreg.dispatch_table[AbandonsWhenCompared(hash(prepared.successor), abandon_again)] = None  # type: ignore[index, assignment]
    del prepared
    print(type(getattr(copied(), "held")) is first, abandon.lived_on, abandon_again.lived_on)  # noqa: B009


def lived_through_a_collection(call: str, allocations: int) -> bool | None:
    prepared = with_a_field()
    copied = CALLS[call](prepared)
    abandon.expect(prepared.original, prepared.successor)
    make_the_next_collection_a_full_one()
    gc.callbacks.append(abandon_in_the_first_full_collection)
    gc.set_threshold(allocations, 0, 0)
    copied()
    gc.set_threshold(0)
    gc.callbacks.clear()

    return abandon.abandoned() is not None if type(prepared.original) is prepared.successor else None


def print_whether_the_class_lived_through_a_collection(call: str) -> None:
    print(True in [lived_through_a_collection(call, allocations) for allocations in range(20)])


def lived_through_a_comparison(call: str, comparisons_before: int) -> list[bool]:
    abandonment = Abandonment()
    prepared = with_a_field()
    copied = CALLS[call](prepared)
    abandonment.expect(prepared.original, prepared.successor)
    key = AbandonsWhenComparedAgain(hash(type(prepared.original)), abandonment, comparisons_before)
    copyreg.dispatch_table[key] = None  # type: ignore[index, assignment]
    copied()
    del copyreg.dispatch_table[key]  # type: ignore[arg-type]

    return abandonment.lived_on


def print_whether_the_class_lived_through_every_comparison(call: str) -> None:
    lived_on = [lived_through_a_comparison(call, comparisons_before) for comparisons_before in range(8)]
    print([] in lived_on, [True] in lived_on, [False] in lived_on)
