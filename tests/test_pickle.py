import copy
import copyreg
import gc
import pickle
import sys
import sysconfig
import weakref
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from dataclasses import InitVar
from functools import partial
from typing import ClassVar, NamedTuple, TypeVar

import pytest

from salix import Struct, replace, set_field

PROTOCOLS = range(2, pickle.HIGHEST_PROTOCOL + 1)


class Frozen(Struct):
    x: object
    y: object = 2


class Mutable(Struct, frozen=False):
    x: object
    y: object = 2


class Nested(Struct):
    inner: Frozen
    label: str = "n"


class Empty(Struct):
    pass


class OwnInit(Struct):
    x: object = 7

    def __init__(self) -> None:
        pass


class Seeded(Struct):
    a: int
    seed: InitVar[int] = 1


class Dicted:
    pass


class WithDict(Struct, Dicted, frozen=False):
    x: object = 0


class Slotted:
    __slots__ = ("extra",)


class CoBase(Struct, Slotted, frozen=False):
    x: object = 0


class Output(OrderedDict, Struct, frozen=False):
    a: int = 0

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


class Refusing(Struct, frozen=False):
    x: int = 0
    __new__ = None


class Reducing(Struct):
    x: int

    def __reduce__(self) -> tuple[type, tuple[int]]:
        return (Reducing, (42,))


class Stateful(Struct, frozen=False):
    x: int

    def __getstate__(self) -> dict[str, int]:
        return {"doubled": self.x * 2}

    def __setstate__(self, state: dict[str, int]) -> None:
        set_field(self, "x", state["doubled"])


class Failure(Exception, Struct):
    code: int


def round_trip(value: object, protocol: int = pickle.HIGHEST_PROTOCOL) -> object:
    return pickle.loads(pickle.dumps(value, protocol))


def all_unset_mutable() -> Mutable:
    instance = Mutable(1)
    del instance.x
    del instance.y

    return instance


@pytest.mark.parametrize(
    "instance",
    [
        Frozen(1),
        Frozen(1, None),
        Nested(Frozen(1)),
        Seeded(3),
        Mutable(1),
        all_unset_mutable(),
    ],
    ids=["frozen", "none-value", "nested", "init-var", "mutable", "all-unset"],
)
def test_a_plain_struct_reduces_exactly_as_object_does(instance: Struct) -> None:
    reduced = instance.__reduce_ex__(4)

    try:
        assert "__slotnames__" not in vars(type(instance))
        assert reduced == object.__reduce_ex__(instance, 4)
    finally:
        with suppress(AttributeError):
            del type(instance).__slotnames__


def reduced_or_refused(reduce: Callable[[int], object]) -> object:
    try:
        return reduce(4)
    except TypeError as error:
        return str(error)


@pytest.mark.parametrize("slotnames", [["x"], ["x", "y"], ["y", "x"]], ids=["partial", "both", "reversed"])
def test_an_assigned_slotnames_reduces_as_object_does(slotnames: list[str]) -> None:
    class Assigned(Struct):
        x: int
        y: int = 2

    Assigned.__slotnames__ = slotnames
    instance = Assigned(1)

    assert reduced_or_refused(instance.__reduce_ex__) == reduced_or_refused(
        lambda protocol: object.__reduce_ex__(instance, protocol)
    )


def synthesized_getstate(self: Struct, name: str) -> object:
    if name == "__getstate__":
        return lambda: {"x": 99}
    raise AttributeError(name)


def intercepted_getstate(self: Struct, name: str) -> object:
    return (lambda: {"x": 99}) if name == "__getstate__" else object.__getattribute__(self, name)


PICKLE_HOOKS = {
    "__reduce__": lambda self: (int, (7,)),
    "__getstate__": lambda self: {"x": 99},
    "__getnewargs__": lambda self: (99,),
    "__getnewargs_ex__": lambda self: ((99,), {}),
    "__getattr__": synthesized_getstate,
    "__getattribute__": intercepted_getstate,
}


@pytest.mark.parametrize("hook", PICKLE_HOOKS)
def test_a_struct_defining_a_pickle_hook_reduces_as_object_does(hook: str) -> None:
    hooked = type(Struct)(f"Hooked{hook}", (Struct,), {"__annotations__": {"x": int}, hook: PICKLE_HOOKS[hook]})
    instance = hooked(1)

    assert reduced_or_refused(instance.__reduce_ex__) == reduced_or_refused(
        lambda protocol: object.__reduce_ex__(instance, protocol)
    )


def test_a_state_key_that_only_compares_equal_to_a_field_name_is_refused() -> None:
    class EqualToX:
        def __hash__(self) -> int:
            return hash("x")

        def __eq__(self, other: object) -> bool:
            return other == "x"

    restored = Frozen.__new__(Frozen)

    with pytest.raises(TypeError, match="not a str"):
        restored.__setstate__((None, {EqualToX(): 42}))


def test_a_replaced_copyreg_newobj_is_what_both_reductions_name(monkeypatch: pytest.MonkeyPatch) -> None:
    class Local(Struct):
        x: int

    def replacement(cls: type, *arguments: object) -> object:
        return cls.__new__(cls, *arguments)

    instance = Local(1)
    monkeypatch.setattr(copyreg, "__newobj__", replacement)

    assert instance.__reduce_ex__(4)[0] is replacement
    assert object.__reduce_ex__(instance, 4)[0] is replacement


def test_a_getstate_hook_still_shapes_the_reduced_state() -> None:
    assert Stateful(3).__reduce_ex__(4)[2] == {"doubled": 6}
    assert round_trip(Stateful(3)) == Stateful(6)


def test_a_state_naming_a_slot_beyond_the_fields_restores_through_the_slot() -> None:
    restored = CoBase.__new__(CoBase)
    restored.__setstate__((None, {"x": 5, "extra": "kept"}))

    assert (restored.x, restored.extra) == (5, "kept")


def test_a_non_struct_restore_reads_the_state_as_it_was_passed() -> None:
    slots = {"a": 1, "b": 2}
    instance_dict = {"c": 3}
    emptied: list[str] = []

    class Impostor(Struct.__mro__[1], list):
        def __setattr__(self, name: str, value: object) -> None:
            object.__setattr__(self, name, value)
            emptied.append(name)
            slots.clear()
            instance_dict.clear()

    restored = Impostor()
    restored.__setstate__((instance_dict, slots))

    assert emptied[0] == "a"
    assert vars(restored) == {"a": 1, "b": 2, "c": 3}


class Triple(Struct, frozen=False):
    x: object = 0
    y: object = 0
    z: object = 0


class WithDictPair(Struct, Dicted, frozen=False):
    x: object = 0
    y: object = 0


class OnDelete:
    def __init__(self, action: Callable[[], None]) -> None:
        self.action = action

    def __del__(self) -> None:
        self.action()


def rewriting(state: dict[str, object]) -> Callable[[], None]:
    return lambda: state.update(dict.fromkeys(state, "rewritten"))


class TextKey(str):
    pass


class ActingKey(str):
    actions: list[Callable[[], None]]

    def act(self) -> None:
        if self.actions:
            self.actions.pop()()


Key = TypeVar("Key", bound=ActingKey)


def acting(key_type: type[Key], text: str, actions: list[Callable[[], None]]) -> Key:
    key = key_type(text)
    key.actions = actions

    return key


class ActingOnHash(ActingKey):
    def __hash__(self) -> int:
        self.act()
        return str.__hash__(self)


class ActingOnComparison(ActingKey):
    __hash__ = str.__hash__

    def __eq__(self, other: object) -> bool:
        self.act()
        return str.__eq__(self, other)


class CollidingOnComparison(ActingOnComparison):
    def __hash__(self) -> int:
        return 1


@pytest.mark.parametrize("only_set_field", ["x", "y"])
@pytest.mark.parametrize("key", [str, TextKey])
def test_a_live_restore_reads_the_fields_as_they_were_passed(key: type[str], only_set_field: str) -> None:
    slots: dict[str, object] = {key("x"): 1, key("y"): 2, key("z"): 3}
    live = Triple.__new__(Triple)
    setattr(live, only_set_field, OnDelete(rewriting(slots)))
    live.__setstate__((None, slots))

    assert slots == {"x": "rewritten", "y": "rewritten", "z": "rewritten"}
    assert (live.x, live.y, live.z) == (1, 2, 3)


def test_a_restore_over_a_set_co_base_slot_reads_the_fields_as_they_were_passed() -> None:
    slots: dict[str, object] = {"extra": 1, "x": 2}
    live = CoBase.__new__(CoBase)
    live.extra = OnDelete(rewriting(slots))
    live.__setstate__((None, slots))

    assert slots == {"extra": "rewritten", "x": "rewritten"}
    assert (live.extra, live.x) == (1, 2)


@pytest.mark.parametrize("key", [str, TextKey])
def test_a_partial_live_restore_shows_the_collector_no_unfinished_tuple(key: type[str]) -> None:
    visited: list[int] = []
    live = Triple.__new__(Triple)
    live.x = OnDelete(
        lambda: visited.append(sum(len(list(found)) for found in gc.get_objects() if type(found) is tuple))
    )
    live.y = "old"
    live.__setstate__((None, {key("x"): 1}))

    assert len(visited) == 1
    assert (live.x, live.y) == (1, "old")


def test_a_fresh_restore_accepts_an_empty_instance_dict_for_a_struct_without_one() -> None:
    fresh = Triple.__new__(Triple)
    fresh.__setstate__(({}, {"x": 1, "y": 2, "z": 3}))

    assert (fresh.x, fresh.y, fresh.z) == (1, 2, 3)


class CoBaseWithDict(CoBase, Dicted, frozen=False):
    pass


def test_a_restore_fills_the_instance_dict_a_slot_name_s_hash_replaced() -> None:
    key_actions: list[Callable[[], None]] = []
    fresh = CoBaseWithDict.__new__(CoBaseWithDict)
    slots: dict[str, object] = {acting(ActingOnHash, "extra", key_actions): 1, "x": 2}
    key_actions.append(lambda: setattr(fresh, "__dict__", {"replaced": True}))
    fresh.__setstate__(({"a": 1}, slots))

    assert vars(fresh) == {"replaced": True, "a": 1}


needs_the_shared_state_read_in_place = pytest.mark.skipif(
    bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
    reason="a free-threaded build copies the shared state with PyDict_Copy first",
)


class WithoutX(WithDictPair, frozen=False):
    x: ClassVar[object] = "class"


@needs_the_shared_state_read_in_place
def test_a_live_restore_fills_the_fields_of_the_class_it_started_with() -> None:
    live = WithoutX("old")

    class Switching(HidingItsEntries):
        def keys(self) -> tuple[str, ...]:
            live.__class__ = WithDictPair
            return ()

    live.__setstate__((Switching(a=1), {"y": 1}))

    assert type(live) is WithDictPair
    assert live.y == 1


def test_a_live_restore_refuses_an_unknown_slot_and_keeps_its_fields() -> None:
    live = Triple(1, 2, 3)

    with pytest.raises(TypeError, match="'unknown', which is not a slot of the struct"):
        live.__setstate__((None, {"x": "new", "unknown": 0}))

    assert (live.x, live.y, live.z) == (1, 2, 3)


def test_a_live_restore_compares_no_field_names_before_it_has_read_the_slots() -> None:
    key_actions: list[Callable[[], None]] = []
    slots: dict[str, object] = {acting(ActingOnComparison, "x", key_actions): 1, "y": 2, "z": 3}
    live = Triple("old", "old", "old")
    key_actions.append(rewriting(slots))
    live.__setstate__((None, slots))
    key_actions.clear()

    assert (live.x, live.y, live.z) == (1, 2, 3)


@pytest.mark.parametrize("mapping", [dict, OrderedDict])
def test_a_live_restore_reads_the_instance_dict_as_it_was_passed(mapping: type[dict[str, object]]) -> None:
    instance_dict = mapping(a=1, b=2)
    live = WithDict.__new__(WithDict)
    live.a = OnDelete(rewriting(instance_dict))
    live.__setstate__((instance_dict, None))

    assert instance_dict == {"a": "rewritten", "b": "rewritten"}
    assert vars(live) == {"a": 1, "b": 2}


def test_an_instance_dict_restores_in_its_own_order_beside_existing_entries() -> None:
    instance_dict = OrderedDict(a=1, b=2)
    instance_dict.move_to_end("a")
    live = WithDict.__new__(WithDict)
    live.note = 0
    live.__setstate__((instance_dict, None))

    assert list(vars(live)) == ["note", "b", "a"]


@pytest.mark.parametrize("shared", [False, True])
def test_a_field_replaced_by_a_restore_leaves_the_instance_dict_as_it_was_passed(shared: bool) -> None:
    instance_dict: dict[str, object] = {"x": 1}
    live = WithDict(OnDelete(rewriting(instance_dict)))
    live.__setstate__((instance_dict, instance_dict if shared else {"x": 1}))

    assert instance_dict == {"x": "rewritten"}
    assert (live.x, vars(live)) == (1, {"x": 1})


def test_a_key_hashed_by_a_fresh_restore_leaves_the_slots_as_they_were_passed() -> None:
    key_actions: list[Callable[[], None]] = []
    slots: dict[str, object] = {acting(ActingOnHash, "extra", key_actions): 1, "x": 2}
    fresh = CoBase.__new__(CoBase)
    key_actions.append(rewriting(slots))
    fresh.__setstate__((None, slots))

    assert slots["x"] == "rewritten"
    assert (fresh.extra, fresh.x) == (1, 2)


@pytest.mark.parametrize("key_type", [ActingOnHash, ActingOnComparison])
def test_a_fresh_restore_keeps_the_entry_its_own_key_removes_when_looked_up(key_type: type[ActingKey]) -> None:
    key_actions: list[Callable[[], None]] = []
    slots: dict[str, object] = {acting(key_type, "extra", key_actions): [0] * 1000}
    fresh = CoBase.__new__(CoBase)
    key_actions.append(slots.clear)
    fresh.__setstate__((None, slots))

    assert slots == {}
    assert fresh.extra == [0] * 1000


def test_a_slot_removed_from_the_state_by_an_earlier_key_s_hash_is_still_refused() -> None:
    key_actions: list[Callable[[], None]] = []
    slots: dict[str, object] = {acting(ActingOnHash, "extra", key_actions): 1, "z": 2}
    fresh = CoBase.__new__(CoBase)
    key_actions.append(lambda: slots.__delitem__("z"))

    with pytest.raises(TypeError, match="'z', which is not a slot of the struct"):
        fresh.__setstate__((None, slots))

    assert slots == {"extra": 1}


def test_a_class_dict_key_compared_by_a_fresh_restore_leaves_the_slots_as_they_were_passed() -> None:
    key_actions: list[Callable[[], None]] = []
    shadow = type(
        "Shadow", (), {acting(ActingOnComparison, "extra", key_actions): 0, "__slots__": ()}
    )

    class Compared(Struct, shadow, Slotted, frozen=False):
        x: object = 0

    slots: dict[str, object] = {"extra": 1, "x": 2}
    fresh = Compared.__new__(Compared)
    key_actions.append(rewriting(slots))
    fresh.__setstate__((None, slots))

    assert slots == {"extra": "rewritten", "x": "rewritten"}
    assert (Slotted.extra.__get__(fresh), fresh.x) == (1, 2)


def test_keys_compared_by_a_fresh_restore_leave_the_instance_dict_as_it_was_passed() -> None:
    key_actions: list[Callable[[], None]] = []
    instance_dict: dict[str, object] = {
        acting(CollidingOnComparison, "a", key_actions): 1,
        acting(CollidingOnComparison, "b", key_actions): 2,
        "c": 3,
    }
    fresh = WithDict.__new__(WithDict)
    key_actions.append(lambda: instance_dict.update(c="rewritten"))
    fresh.__setstate__((instance_dict, None))
    key_actions.clear()

    assert sorted(vars(fresh).items()) == [("a", 1), ("b", 2), ("c", 3)]


@pytest.mark.parametrize("set_names", [(), ("note",)])
def test_a_restore_reuses_the_hashes_the_instance_dict_was_built_with(set_names: tuple[str, ...]) -> None:
    key_actions: list[Callable[[], None]] = []

    def refuse() -> None:
        raise ValueError("hashed again")

    instance_dict: dict[str, object] = {acting(ActingOnHash, "hashed_once", key_actions): 1, "b": 2}
    restored = WithDict.__new__(WithDict)
    for name in set_names:
        setattr(restored, name, 0)
    key_actions.append(refuse)
    restored.__setstate__((instance_dict, {"x": 7}))
    key_actions.clear()

    assert restored.x == 7
    assert sorted(vars(restored)) == sorted(("hashed_once", "b", *set_names))


class HidingItsEntries(dict[str, object]):
    def __iter__(self) -> Iterator[str]:
        return iter(())

    def keys(self) -> tuple[str, ...]:
        return ()


@needs_the_shared_state_read_in_place
def test_a_live_restore_reads_the_slots_a_dict_subclass_hides() -> None:
    live = Triple("old", "old", "old")
    live.__setstate__((None, HidingItsEntries(x=1, y=2, z=3)))

    assert (live.x, live.y, live.z) == (1, 2, 3)


@needs_the_shared_state_read_in_place
def test_a_restore_compares_no_slot_names_of_a_dict_with_deleted_entries() -> None:
    key_actions: list[Callable[[], None]] = []
    slots: dict[str, object] = {str(index): index for index in range(40)}
    slots.update({
        acting(CollidingOnComparison, "x", key_actions): 1,
        acting(CollidingOnComparison, "y", key_actions): 2,
        "z": 3,
    })
    for index in range(40):
        del slots[str(index)]
    fresh = Triple.__new__(Triple)
    key_actions.append(rewriting(slots))
    fresh.__setstate__((None, slots))
    unused_actions = len(key_actions)
    key_actions.clear()

    assert unused_actions == 1
    assert (fresh.x, fresh.y, fresh.z) == (1, 2, 3)


class ShowingAnAbsentEntry(dict[str, object]):
    def __iter__(self) -> Iterator[str]:
        return iter(("a",))

    def keys(self) -> tuple[str, ...]:
        return ("a",)

    def __getitem__(self, name: str) -> object:
        return "shown"


@needs_the_shared_state_read_in_place
def test_a_live_restore_keeps_the_class_it_started_with_alive() -> None:
    dropped = type(
        "Dropped", (WithDictPair,), {"__annotations__": {"x": ClassVar[object]}, "x": "class"}, frozen=False
    )
    reference = weakref.ref(dropped)
    live = dropped("old")
    del dropped
    alive: list[bool] = []

    class Dropping(HidingItsEntries):
        def keys(self) -> tuple[str, ...]:
            live.__class__ = WithDictPair
            gc.collect()
            alive.append(reference() is not None)
            return ()

    live.__setstate__((Dropping(a=1), {"y": 1}))

    assert alive == [True]
    assert live.y == 1


@needs_the_shared_state_read_in_place
def test_a_live_restore_refuses_the_instance_dict_a_dict_subclass_hides() -> None:
    live = Triple(1, 2, 3)

    with pytest.raises(AttributeError, match="has no instance __dict__"):
        live.__setstate__((HidingItsEntries(a=1), None))


class RaisingFromKeys(dict[str, object]):
    error: type[BaseException] = ValueError

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def keys(self) -> tuple[str, ...]:
        raise self.error("keys raised")


class InterruptedInKeys(RaisingFromKeys):
    error = KeyboardInterrupt


class FrozenWithDict(Struct, Dicted):
    x: object = 0


def frozen_with_an_instance_dict_entry() -> FrozenWithDict:
    frozen = FrozenWithDict(1)
    vars(frozen)["a"] = 0

    return frozen


@needs_the_shared_state_read_in_place
@pytest.mark.parametrize(
    ("receiver", "slots", "error", "message"),
    [
        (Triple(1), {"unknown": 0}, TypeError, "'unknown', which is not a slot of the struct"),
        (CoBase(1), {TextKey("unknown"): 0}, TypeError, "'unknown', which is not a slot of the struct"),
        (Triple.__new__(Triple), {"unknown": 0}, TypeError, "'unknown', which is not a slot of the struct"),
        (WithDictPair(1), {1: 0}, TypeError, "names a slot with a int, not a str"),
        (frozen_with_an_instance_dict_entry(), {"x": 2}, TypeError, "into a live frozen 'FrozenWithDict'"),
        (frozen_with_an_instance_dict_entry(), None, TypeError, "into a live frozen 'FrozenWithDict'"),
        (Triple(1), {"x": 2}, AttributeError, "has no instance __dict__"),
        (Triple(1), None, AttributeError, "has no instance __dict__"),
    ],
)
def test_a_refusal_comes_before_the_error_the_instance_dict_s_keys_raises(
    receiver: Struct, slots: dict[str, object] | None, error: type[Exception], message: str
) -> None:
    with pytest.raises(error, match=message) as refusal:
        receiver.__setstate__((RaisingFromKeys(a=1), slots))

    assert refusal.value.__context__ is None


def test_a_refusal_does_not_replace_an_interrupt() -> None:
    with pytest.raises(KeyboardInterrupt):
        Triple(1).__setstate__((InterruptedInKeys(a=1), {"unknown": 0}))


@pytest.mark.parametrize("slots", [{"x": 2}, {TextKey("x"): 2}, None])
def test_a_live_restore_that_is_not_refused_raises_the_error_the_instance_dict_s_keys_raises(
    slots: dict[str, object] | None,
) -> None:
    live = WithDictPair(1)

    with pytest.raises(ValueError, match="keys raised"):
        live.__setstate__((RaisingFromKeys(a=1), slots))

    assert live.x == 1
    assert vars(live) == {}


def test_a_live_restore_ignores_the_entries_an_empty_dict_subclass_shows() -> None:
    without_dict, with_dict = Triple(1, 2, 3), WithDictPair(1, 2)
    without_dict.__setstate__((ShowingAnAbsentEntry(), None))
    with_dict.__setstate__((ShowingAnAbsentEntry(), None))

    assert vars(with_dict) == {}


needs_a_collection_without_bytecode = pytest.mark.skipif(
    sys.version_info >= (3, 12),
    reason="from 3.12 a collection waits for the next bytecode, and none runs before the restore has read the slots",
)


class CyclicOnDelete:
    __slots__ = ("action", "cycle")

    def __init__(self, action: Callable[[], None]) -> None:
        self.cycle = self
        self.action = action

    def __del__(self) -> None:
        self.action()


class Restore(NamedTuple):
    receiver: Struct
    state: tuple[dict[str, object] | None, dict[str, object]]
    finalizer: Callable[[], None]


class Outcome(NamedTuple):
    restore: Restore
    refusal: str | None
    collected_during_the_restore: bool


def outcome_of_collecting(prepare: Callable[[], Restore], allocations: int) -> Outcome:
    gc.collect()
    restore = prepare()
    progress: list[str] = []
    progress_when_collected: list[list[str]] = []

    def finalize() -> None:
        progress_when_collected.append(progress.copy())
        restore.finalizer()

    steps_without_bytecode_between = map(
        partial.__call__,
        [
            partial(progress.append, "started"),
            partial(restore.receiver.__setstate__, restore.state),
            partial(progress.append, "finished"),
        ],
    )
    threshold = gc.get_threshold()
    drained_free_list = [{} for _ in range(200)]
    CyclicOnDelete(finalize)
    gc.set_threshold(gc.get_count()[0] + allocations)
    try:
        list(steps_without_bytecode_between)
        refusal = None
    except TypeError as error:
        refusal = str(error)
    finally:
        collected_during_the_restore = progress_when_collected == [["started"]]
        gc.collect()
        gc.set_threshold(*threshold)
    drained_free_list.clear()

    return Outcome(restore, refusal, collected_during_the_restore)


def outcomes_of_collecting_at_each_allocation(prepare: Callable[[], Restore]) -> list[Outcome]:
    outcomes = [outcome_of_collecting(prepare, allocations) for allocations in range(1, 10)]

    assert any(outcome.collected_during_the_restore for outcome in outcomes)

    return outcomes


@needs_a_collection_without_bytecode
@pytest.mark.parametrize("set_name", ["x", "note"])
def test_a_restore_that_collects_garbage_reads_both_parts_at_one_moment(set_name: str) -> None:
    def prepare() -> Restore:
        instance_dict: dict[str, object] = {"removed": 0, "removed too": 0, "a": 1}
        del instance_dict["removed"], instance_dict["removed too"]
        slots: dict[str, object] = {"x": 1, "y": 1}
        receiver = WithDictPair.__new__(WithDictPair)
        setattr(receiver, set_name, "old")

        def rewrite_both_parts() -> None:
            rewriting(instance_dict)()
            rewriting(slots)()

        return Restore(receiver, (instance_dict, slots), rewrite_both_parts)

    for (receiver, _, _), refusal, _ in outcomes_of_collecting_at_each_allocation(prepare):
        assert refusal is None
        assert len({receiver.x, receiver.y, receiver.a}) == 1


@needs_a_collection_without_bytecode
def test_a_restore_that_collects_garbage_reads_the_instance_dict_the_finalizer_filled() -> None:
    def prepare() -> Restore:
        instance_dict: dict[str, object] = {}
        slots: dict[str, object] = {"x": 1, "y": 1}

        def fill_and_rewrite() -> None:
            instance_dict["a"] = "rewritten"
            rewriting(slots)()

        return Restore(WithDictPair("old", "old"), (instance_dict, slots), fill_and_rewrite)

    for (receiver, _, _), refusal, _ in outcomes_of_collecting_at_each_allocation(prepare):
        assert refusal is None
        assert (receiver.x == "rewritten") == ("a" in vars(receiver))


@needs_a_collection_without_bytecode
def test_a_restore_that_collects_garbage_keeps_to_the_slots_it_has_copied() -> None:
    def prepare() -> Restore:
        slots: dict[str, object] = {"extra": 1}

        class Refilling(HidingItsEntries):
            def keys(self) -> tuple[str, ...]:
                slots.update(x="late")
                return ()

        return Restore(CoBaseWithDict.__new__(CoBaseWithDict), (Refilling(a=1), slots), slots.clear)

    for (receiver, _, _), refusal, _ in outcomes_of_collecting_at_each_allocation(prepare):
        assert refusal is None
        assert not hasattr(receiver, "x")


class FrozenAfterwards(WithDictPair, frozen=True):
    pass


@needs_a_collection_without_bytecode
def test_a_restore_that_collects_garbage_keeps_to_the_class_it_started_with() -> None:
    def prepare() -> Restore:
        receiver = WithDictPair("old", "old")

        return Restore(
            receiver, ({"a": 1}, {"x": 5}), lambda: setattr(receiver, "__class__", FrozenAfterwards)
        )

    for (receiver, _, _), refusal, collected_during in outcomes_of_collecting_at_each_allocation(prepare):
        if collected_during:
            assert refusal is None
            assert (type(receiver), receiver.x, receiver.a) == (FrozenAfterwards, 5, 1)


@needs_a_collection_without_bytecode
def test_a_restore_that_collects_garbage_twice_keeps_the_class_it_started_with_alive() -> None:
    unreachable_classes: list[type] = []
    unreachable_when_read: list[list[str]] = []

    class Resurrecting(type(WithDictPair)):
        def __del__(cls) -> None:
            unreachable_classes.append(cls)

    def prepare() -> Restore:
        unreachable_classes.clear()
        classes = [Resurrecting(name, (WithDictPair,), {}, frozen=False) for name in ("Started", "Unused")]
        receiver = classes[0]("old")
        allocated: list[dict[str, object]] = []

        class Observing(HidingItsEntries):
            def keys(self) -> tuple[str, ...]:
                unreachable_when_read.append([cls.__name__ for cls in unreachable_classes])
                return ()

        def drop_both_classes_and_collect_at_the_next_allocation() -> None:
            receiver.__class__ = WithDictPair
            classes.clear()
            allocated.extend({} for _ in range(10))
            gc.set_threshold(1, 0)

        return Restore(
            receiver, (Observing(a=1), {"x": 5}), drop_both_classes_and_collect_at_the_next_allocation
        )

    unreachable_after_a_collection_during_the_restore = [
        unreachable
        for outcome, unreachable in zip(
            outcomes_of_collecting_at_each_allocation(prepare), unreachable_when_read, strict=True
        )
        if outcome.collected_during_the_restore
    ]

    assert ["Unused"] in unreachable_after_a_collection_during_the_restore
    assert not any("Started" in unreachable for unreachable in unreachable_after_a_collection_during_the_restore)


@needs_a_collection_without_bytecode
def test_a_restore_that_collects_garbage_reads_the_slots_the_finalizer_left() -> None:
    names = [f"name{index}" for index in range(24)]
    wide = type("Wide", (Struct,), {"__annotations__": dict.fromkeys(names, object)}, frozen=False)

    def prepare() -> Restore:
        slots: dict[str, object] = {TextKey(name): 1 for name in names}

        return Restore(wide(*["old"] * len(names)), (None, slots), lambda: slots.__delitem__(names[0]))

    for (receiver, _, _), refusal, collected_during in outcomes_of_collecting_at_each_allocation(prepare):
        assert refusal is None
        assert all(getattr(receiver, name) == 1 for name in names[1:])
        if collected_during:
            assert getattr(receiver, names[0]) == "old"


@needs_a_collection_without_bytecode
def test_a_restore_finishes_when_every_collection_changes_the_slots_and_leaves_garbage() -> None:
    names = [f"name{index}" for index in range(12)]
    wide = type("Wide", (Struct,), {"__annotations__": dict.fromkeys(names, object)}, frozen=False)
    most_collections = 1000
    collections: list[int] = []

    def prepare() -> Restore:
        slots: dict[str, object] = {TextKey(name): 1 for name in names}
        receiver = wide.__new__(wide)
        allocated: list[dict[str, object]] = []
        collections.append(0)

        def change_the_slots_and_leave_garbage() -> None:
            if hasattr(receiver, names[-1]) or collections[-1] == most_collections:
                return
            collections[-1] += 1
            if names[0] in slots:
                del slots[names[0]]
            else:
                slots[TextKey(names[0])] = 1
            CyclicOnDelete(change_the_slots_and_leave_garbage)
            allocated.extend({} for _ in range(10))
            gc.set_threshold(1)

        return Restore(receiver, (None, slots), change_the_slots_and_leave_garbage)

    for allocations in range(1, 10):
        assert outcome_of_collecting(prepare, allocations).refusal is None

    assert 0 < max(collections) < most_collections


@pytest.mark.parametrize("enabled", [False, True])
def test_a_restore_leaves_automatic_collection_as_it_was(enabled: bool) -> None:
    was_enabled = gc.isenabled()
    (gc.enable if enabled else gc.disable)()
    try:
        fresh = CoBase.__new__(CoBase)
        fresh.__setstate__((None, {"extra": 1, "x": 2}))
        enabled_afterwards = gc.isenabled()
    finally:
        (gc.enable if was_enabled else gc.disable)()

    assert enabled_afterwards == enabled
    assert (fresh.extra, fresh.x) == (1, 2)


@needs_a_collection_without_bytecode
@pytest.mark.parametrize("live", [False, True])
def test_a_restore_that_collects_garbage_refuses_the_slot_the_finalizer_added(live: bool) -> None:
    def prepare() -> Restore:
        slots: dict[str, object] = {"x": 1, "y": 2}

        return Restore(
            WithDictPair("old", "old") if live else WithDictPair.__new__(WithDictPair),
            ({"a": 1}, slots),
            lambda: slots.update(x="rewritten", unknown=3),
        )

    outcomes = outcomes_of_collecting_at_each_allocation(prepare)

    assert {refusal is None for _, refusal, _ in outcomes} == {False, True}
    for (receiver, _, _), refusal, _ in outcomes:
        if refusal is None:
            assert (receiver.x, receiver.y) == (1, 2)
        else:
            assert "'unknown', which is not a slot of the struct" in refusal


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_frozen_struct_round_trips(protocol: int) -> None:
    first = object()
    original = Frozen((1, "a"), None)

    assert round_trip(original, protocol) == original
    assert round_trip(Frozen(first), protocol).y == 2
    assert type(round_trip(original, protocol)) is Frozen


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_mutable_struct_round_trips(protocol: int) -> None:
    assert round_trip(Mutable([1], {"k": None}), protocol) == Mutable([1], {"k": None})


def test_none_is_a_value_and_an_unset_field_stays_unset() -> None:
    unset = Frozen.__new__(Frozen)
    set_field(unset, "y", None)

    loaded = round_trip(unset)

    assert loaded.y is None
    assert repr(loaded) == "Frozen(x=<unset>, y=None)"


def test_a_nested_frozen_struct_round_trips() -> None:
    assert round_trip(Nested(Frozen(1))) == Nested(Frozen(1))


def test_a_frozen_cycle_built_through_set_field_round_trips() -> None:
    holder = Frozen(None)
    set_field(holder, "x", holder)

    loaded = round_trip(holder)

    assert loaded.x is loaded


def test_a_mutable_cycle_round_trips() -> None:
    holder = Mutable(None)
    holder.x = holder

    loaded = round_trip(holder)

    assert loaded.x is loaded


def test_an_own_init_struct_restores_what_it_holds_rather_than_rerunning_init() -> None:
    held = OwnInit()
    set_field(held, "x", 99)

    assert round_trip(held).x == 99


def test_an_init_var_struct_round_trips_its_fields() -> None:
    assert round_trip(Seeded(3, 9)) == Seeded(3)


def test_the_instance_dict_and_a_co_base_slot_round_trip() -> None:
    with_dict = WithDict(5)
    with_dict.note = "kept"
    co_base = CoBase(3)
    co_base.extra = 4

    assert vars(round_trip(with_dict)) == {"note": "kept"}
    assert round_trip(with_dict).x == 5
    assert round_trip(co_base).extra == 4


def test_an_ordered_dict_co_base_round_trips_its_items_through_its_own_reduce() -> None:
    output = Output()
    output["key"] = 1

    assert round_trip(output)["key"] == 1


@pytest.mark.skipif(
    sys.version_info < (3, 11), reason="OrderedDict.__reduce__ carries no slot state before 3.11"
)
def test_an_ordered_dict_co_base_restores_its_field_into_the_constructed_instance() -> None:
    output = Output()
    output.a = 3

    assert round_trip(output).a == 3


@pytest.mark.parametrize("protocol", range(pickle.HIGHEST_PROTOCOL + 1))
def test_an_interned_struct_loads_as_the_singleton(protocol: int) -> None:
    assert round_trip(Empty(), protocol) is Empty()


@pytest.mark.parametrize("protocol", [0, 1])
def test_protocols_below_two_are_refused_by_name(protocol: int) -> None:
    with pytest.raises(TypeError, match=r"struct 'Frozen' pickles with protocol 2 or higher"):
        pickle.dumps(Frozen(1), protocol)


def test_a_live_frozen_struct_refuses_new_state() -> None:
    live = Frozen(1)

    with pytest.raises(TypeError, match="cannot restore state into a live frozen 'Frozen'"):
        live.__setstate__((None, {"x": 2}))

    assert live.x == 1


def test_a_live_mutable_struct_takes_new_state_like_assignment() -> None:
    live = Mutable(1)
    live.__setstate__((None, {"x": 2}))

    assert live.x == 2


def test_malformed_state_leaves_a_fresh_struct_untouched() -> None:
    fresh = Frozen.__new__(Frozen)

    with pytest.raises(TypeError, match="'z', which is not a slot of the struct"):
        fresh.__setstate__((None, {"x": 1, "z": 2}))

    with pytest.raises(TypeError, match="state must be None, a dict"):
        fresh.__setstate__([1, 2])

    assert repr(fresh) == "Frozen(x=<unset>, y=<unset>)"


def test_a_cannot_create_struct_refuses_at_load() -> None:
    payload = pickle.dumps(Mutable(1), 2).replace(b"\nMutable\n", b"\nRefusing\n")

    with pytest.raises(TypeError):
        pickle.loads(payload)


def test_an_exception_struct_keeps_its_own_reduce_at_every_protocol() -> None:
    for protocol in range(pickle.HIGHEST_PROTOCOL + 1):
        assert round_trip(Failure(3), protocol).code == 3


def test_copy_and_deepcopy_honor_a_body_reduce() -> None:
    assert round_trip(Reducing(1)).x == 42
    assert copy.copy(Reducing(1)).x == 42
    assert copy.deepcopy(Reducing(1)).x == 42


def test_copy_and_deepcopy_honor_a_body_state_pair() -> None:
    assert round_trip(Stateful(2)).x == 4
    assert copy.copy(Stateful(2)).x == 4
    assert copy.deepcopy(Stateful(2)).x == 4


def test_a_struct_without_hooks_copies_shallow_and_deep() -> None:
    original = Mutable([1])

    assert copy.copy(original).x is original.x
    assert copy.deepcopy(original).x is not original.x


class ReducingCoBase:
    def __reduce_ex__(self, protocol: int) -> tuple[type, tuple[str]]:
        return (str, ("co-base reduce",))


class WithReducingCoBase(Struct, ReducingCoBase, frozen=False):
    x: int = 1


class ClassReducingCoBase:
    @classmethod
    def __reduce_ex__(cls, protocol: int) -> tuple[type, tuple[str]]:
        return (str, (f"{cls.__name__} at {protocol}",))


class WithClassReducingCoBase(Struct, ClassReducingCoBase, frozen=False):
    x: int = 1


class RestoringCoBase:
    def __setstate__(self, state: object) -> None:
        set_field(self, "x", 42)


class WithRestoringCoBase(Struct, RestoringCoBase, frozen=False):
    x: int = 1


class ClassRestoringCoBase:
    restored: object = None

    @classmethod
    def __setstate__(cls, state: object) -> None:
        cls.restored = state


class WithClassRestoringCoBase(Struct, ClassRestoringCoBase, frozen=False):
    x: int = 1


class NoReduceEx(Struct, frozen=False):
    x: object
    __reduce_ex__ = None


class GetStateOnly(Struct, frozen=False):
    x: int

    def __getstate__(self) -> dict[str, int]:
        return {"x": self.x}


class Late(Struct, frozen=False):
    x: int


def test_a_co_base_reduce_ex_steers_pickle_copy_and_deepcopy():
    assert round_trip(WithReducingCoBase()) == "co-base reduce"
    assert copy.copy(WithReducingCoBase()) == "co-base reduce"
    assert copy.deepcopy(WithReducingCoBase()) == "co-base reduce"


def test_a_classmethod_co_base_reduce_ex_receives_only_the_protocol():
    assert round_trip(WithClassReducingCoBase(), 3) == "WithClassReducingCoBase at 3"
    assert copy.copy(WithClassReducingCoBase()) == "WithClassReducingCoBase at 4"


def test_a_co_base_setstate_restores_through_pickle_and_copy():
    assert round_trip(WithRestoringCoBase()).x == 42
    assert copy.copy(WithRestoringCoBase()).x == 42
    assert copy.deepcopy(WithRestoringCoBase()).x == 42


def test_a_classmethod_co_base_setstate_receives_only_the_state():
    round_trip(WithClassRestoringCoBase(5))

    assert WithClassRestoringCoBase.restored == (None, {"x": 5})


def test_a_none_reduce_ex_leaves_copy_on_the_struct_s_own_path():
    original = NoReduceEx([1])

    assert copy.copy(original).x is original.x
    assert copy.deepcopy(original).x == [1]
    assert copy.deepcopy(original).x is not original.x


def test_dict_state_on_a_struct_without_an_instance_dict_names_the_struct():
    message = "struct 'GetStateOnly' has no instance __dict__ to restore dict state into"

    with pytest.raises(AttributeError, match=message):
        round_trip(GetStateOnly(5))

    with pytest.raises(AttributeError, match=message):
        copy.copy(GetStateOnly(5))


def test_dict_state_on_a_live_frozen_struct_is_refused_as_live():
    with pytest.raises(TypeError, match="cannot restore state into a live frozen 'Frozen'"):
        Frozen(1).__setstate__({"x": 2})


@pytest.mark.xfail(strict=True, reason="copy reads a class's reduce hooks when the class is created")
def test_copy_honors_a_hook_assigned_after_the_class_statement():
    Late.__getstate__ = lambda self: (None, {"x": self.x + 100})

    assert round_trip(Late(5)).x == 105
    assert copy.copy(Late(5)).x == 105


class DictCoBase(dict, Struct, frozen=False):
    a: int = 0

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


class SetCoBase(set, Struct, frozen=False):
    a: int = 0

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


class ListCoBase(list, Struct, frozen=False):
    a: int = 0

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


class OrderedCoBase(OrderedDict, Struct, frozen=False):
    a: int = 0

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


def filled_builtin_co_bases() -> list[object]:
    as_dict = DictCoBase()
    as_dict["k"] = 1
    as_set = SetCoBase()
    as_set.add(1)
    as_list = ListCoBase()
    as_list.append(1)
    as_ordered = OrderedCoBase()
    as_ordered["k"] = 1

    for value in (as_dict, as_set, as_list, as_ordered):
        value.a = 3

    return [as_dict, as_set, as_list, as_ordered]


@pytest.mark.parametrize("duplicate", [copy.copy, copy.deepcopy, round_trip], ids=["copy", "deepcopy", "pickle"])
def test_a_builtin_co_base_keeps_its_items_through_every_duplication(duplicate):
    for original in filled_builtin_co_bases():
        duplicated = duplicate(original)

        assert type(duplicated) is type(original)
        assert sorted(duplicated) == sorted(original)


@pytest.mark.skipif(
    sys.version_info < (3, 11), reason="set and OrderedDict reduce without slot state before 3.11"
)
@pytest.mark.parametrize("duplicate", [copy.copy, copy.deepcopy, round_trip], ids=["copy", "deepcopy", "pickle"])
def test_a_builtin_co_base_keeps_its_field_through_every_duplication(duplicate):
    for original in filled_builtin_co_bases():
        assert duplicate(original).a == 3


class NoReduceExWithReduce(Struct, frozen=False):
    x: int
    __reduce_ex__ = None

    def __reduce__(self) -> tuple[type, tuple[str]]:
        return (str, ("via reduce",))


class NoReduceExOverDict(dict, Struct, frozen=False):
    a: int = 0
    __reduce_ex__ = None

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


class HiddenReduceEx(Struct, frozen=False):
    x: object

    def __getstate__(self) -> tuple[None, dict[str, object]]:
        return (None, {"x": self.x})

    def __getattribute__(self, name: str) -> object:
        if name == "__reduce_ex__":
            raise AttributeError(name)

        return object.__getattribute__(self, name)


def test_a_none_reduce_ex_falls_back_to_a_body_reduce_as_copy_dot_py_does():
    assert copy.copy(NoReduceExWithReduce(1)) == "via reduce"
    assert copy.deepcopy(NoReduceExWithReduce(1)) == "via reduce"


def test_a_none_reduce_ex_over_builtin_storage_falls_back_to_reduce_not_the_struct_s_copy():
    with pytest.raises(TypeError, match="cannot be pickled"):
        copy.copy(NoReduceExOverDict())


def test_a_reduce_ex_that_raises_attribute_error_counts_as_absent():
    original = HiddenReduceEx([1])

    assert copy.copy(original).x is original.x


class SlottedExtra:
    __slots__ = ("extra",)


class ExtraAttribute:
    extra = 5


class ShadowedSlot(Struct, ExtraAttribute, SlottedExtra, frozen=False):
    y: int = 0


def test_a_co_base_slot_behind_a_plain_class_attribute_restores():
    shadowed = ShadowedSlot()
    shadowed.extra = 9

    assert round_trip(shadowed).extra == 9


@pytest.mark.parametrize("make", [lambda: Mutable(1), WithDict, CoBase], ids=["plain", "instance dict", "co-base slot"])
def test_python_level_storage_stays_on_the_struct_s_own_copy(make, monkeypatch):
    reductions = []
    instance = make()
    monkeypatch.setattr(type(instance), "__reduce_ex__", lambda self, protocol: reductions.append(protocol), raising=False)

    copy.copy(instance)
    copy.deepcopy(instance)

    assert reductions == []


def test_a_c_defined_co_base_refuses_duplication_like_a_stock_subclass():
    element_tree = pytest.importorskip("_elementtree")

    class BuilderCoBase(element_tree.TreeBuilder, Struct, frozen=False):
        a: int = 0

        def __new__(cls, *args: object) -> object:
            return super().__new__(cls, *args)

    class StockBuilder(element_tree.TreeBuilder):
        pass

    for duplicate in (copy.copy, copy.deepcopy, round_trip):
        with pytest.raises(TypeError, match="cannot pickle 'StockBuilder' object"):
            duplicate(StockBuilder())

        with pytest.raises(TypeError, match="cannot pickle 'BuilderCoBase' object"):
            duplicate(BuilderCoBase())


class InitSetCoBase(set, Struct):
    a: int = 0

    def __init__(self, items: Iterable[object] = (), a: int = 0) -> None:
        super().__init__(items)
        set_field(self, "a", a)


class InitOrderedCoBase(OrderedDict, Struct):
    a: int = 0

    def __init__(self, items: Iterable[tuple[object, object]] = (), a: int = 0) -> None:
        super().__init__(items)
        set_field(self, "a", a)


class RequiredSetCoBase(set, Struct):
    a: int

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


class RequiredOrderedCoBase(OrderedDict, Struct):
    a: int

    def __new__(cls, *args: object) -> object:
        return super().__new__(cls, *args)


class StockSlottedSet(set):
    __slots__ = ("a",)


class StockSlottedOrdered(OrderedDict):
    __slots__ = ("a",)


def test_a_value_co_base_whose_new_construction_skips_is_refused():
    with pytest.raises(TypeError, match="a struct cannot extend float"):

        class FloatCoBase(float, Struct, frozen=False):
            a: int = 0


@pytest.mark.parametrize(
    "make",
    [lambda: InitSetCoBase([1], a=7), lambda: InitOrderedCoBase([("k", 1)], a=7)],
    ids=["set", "OrderedDict"],
)
@pytest.mark.parametrize("duplicate", [copy.copy, copy.deepcopy, round_trip], ids=["copy", "deepcopy", "pickle"])
def test_a_frozen_struct_refuses_state_once_its_co_base_reduce_has_called_the_class(make, duplicate):
    if sys.version_info >= (3, 11):
        with pytest.raises(TypeError, match="cannot restore state into a live frozen"):
            duplicate(make())
    else:
        original = make()
        duplicated = duplicate(original)
        co_base = type(original).__bases__[0]

        assert (duplicated.a, co_base(duplicated)) == (0, co_base(original))


@pytest.mark.parametrize(
    ("ours", "stock", "items"),
    [
        (RequiredSetCoBase, StockSlottedSet, [1]),
        (RequiredOrderedCoBase, StockSlottedOrdered, [("k", 1)]),
    ],
    ids=["set", "OrderedDict"],
)
@pytest.mark.parametrize("duplicate", [copy.copy, copy.deepcopy, round_trip], ids=["copy", "deepcopy", "pickle"])
def test_a_class_calling_co_base_carries_field_state_like_a_stock_slotted_subclass(ours, stock, items, duplicate):
    original = ours(items)
    set_field(original, "a", 7)
    stock_original = stock(items)
    stock_original.a = 7

    assert getattr(duplicate(original), "a", None) == getattr(duplicate(stock_original), "a", None)
    assert getattr(duplicate(original), "a", None) == (7 if sys.version_info >= (3, 11) else None)



def rebuilt_from_its_reduction(instance: Struct) -> object:
    function, arguments, state, *_ = instance.__reduce_ex__(4)
    rebuilt = function(*arguments)
    rebuilt.__setstate__(state)

    return rebuilt



class DuplicatingHooks:
    def __copy__(self) -> str:
        return "copied by the base"

    def __deepcopy__(self, memo: dict) -> str:
        return "deep-copied by the base"

    def __reduce_ex__(self, protocol: int) -> tuple:
        return (str, ("reduced by the base",))


def made_while_its_class_is_created(
    window: str, bases: tuple[type, ...], during_creation: Callable[[object], None]
) -> Struct:
    made: list[Struct] = []

    def record(cls: type) -> None:
        instance = cls.__new__(cls)
        instance.__setstate__((None, {"count": 5}))
        during_creation(instance)
        made.append(instance)

    if window == "init_subclass":

        class Base(*bases):
            def __init_subclass__(cls, **keywords: object) -> None:
                super().__init_subclass__(**keywords)
                record(cls)

        class Fielded(Base):
            count: int = 1

    else:

        class Hook:
            def __set_name__(self, owner: type, name: str) -> None:
                record(owner)

        class Fielded(*bases):
            count: int = 1
            hook = Hook()

    [instance] = made

    return instance


DUPLICATIONS = pytest.mark.parametrize(
    ("operation", "during_creation", "after_creation"),
    [
        ("copy", copy.copy, copy.copy),
        ("deepcopy", copy.deepcopy, copy.deepcopy),
        ("pickle", pickle.dumps, rebuilt_from_its_reduction),
        ("replace", replace, replace),
    ],
    ids=["copy", "deepcopy", "pickle", "replace"],
)


@pytest.mark.parametrize("window", ["init_subclass", "set_name"])
@DUPLICATIONS
def test_a_struct_is_duplicated_only_once_its_class_is_created(window, operation, during_creation, after_creation):
    def refused(instance: object) -> None:
        with pytest.raises(
            TypeError, match=f"^cannot {operation} 'Fielded' until its class has finished being created$"
        ):
            during_creation(instance)

    instance = made_while_its_class_is_created(window, (Struct,), refused)
    duplicated = after_creation(instance)

    assert duplicated == instance
    assert duplicated.count == 5


@pytest.mark.parametrize("window", ["init_subclass", "set_name"])
@pytest.mark.parametrize(
    ("duplicate", "expected"),
    [
        (copy.copy, "copied by the base"),
        (copy.deepcopy, "deep-copied by the base"),
        (lambda instance: pickle.loads(pickle.dumps(instance)), "reduced by the base"),
    ],
    ids=["copy", "deepcopy", "pickle"],
)
def test_a_base_class_duplicating_hook_runs_while_the_class_is_created(window, duplicate, expected):
    def answered_by_the_base(instance: object) -> None:
        assert duplicate(instance) == expected

    made_while_its_class_is_created(window, (Struct, DuplicatingHooks), answered_by_the_base)


@pytest.mark.parametrize("window", ["init_subclass", "set_name"])
def test_a_copyreg_reducer_answers_while_the_class_is_created(window):
    def answered_by_copyreg(instance: object) -> None:
        cls = type(instance)
        copyreg.pickle(cls, lambda value: (str, ("reduced by copyreg",)))

        try:
            assert [copy.copy(instance), copy.deepcopy(instance), round_trip(instance)] == [
                "reduced by copyreg"
            ] * 3
        finally:
            del copyreg.dispatch_table[cls]

    made_while_its_class_is_created(window, (Struct,), answered_by_copyreg)
