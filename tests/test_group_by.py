import gc
import random
import sys
import sysconfig
from collections.abc import Callable, Hashable, Iterable, Iterator
from functools import partial
from operator import itemgetter
from typing import TypeVar

import pytest
from hostile import (
    ITERABLES,
    KEYS,
    Disruptive,
    Key,
    holders,
    ordered,
    outcome,
)

from salix import Struct, getter, group_by, set_field

T = TypeVar("T")
K = TypeVar("K")


class Item(Struct, eq=False):
    key: object
    size: int = 0


class Position(Struct):
    line: int


class Other(Struct):
    key: object = ()


def expected(key: Callable[[T], K], items: Iterable[T]) -> dict[K, tuple[T, ...]]:
    groups: dict[K, list[T]] = {}

    for item in items:
        groups.setdefault(key(item), []).append(item)

    return {found: tuple(group) for found, group in groups.items()}


READS = pytest.mark.parametrize(
    "read", [getter(Item, Item.key), lambda item: item.key], ids=["getter", "function"]
)


@pytest.mark.parametrize("items", ITERABLES.values(), ids=ITERABLES.keys())
@pytest.mark.parametrize("key", [type, str, lambda item: None])
def test_group_by_equals_the_loop_for_any_items(
    items: Callable[[], Iterable[object]], key: Callable[[object], object]
) -> None:
    assert ordered(lambda: group_by(key, items())) == ordered(lambda: expected(key, items()))


@READS
@pytest.mark.parametrize("keys", KEYS.values(), ids=KEYS.keys())
@pytest.mark.parametrize("container", [tuple, list, iter])
def test_group_by_equals_the_loop_for_any_keys(
    keys: tuple[object, ...],
    read: Callable[[Item], object],
    container: Callable[[tuple[Item, ...]], Iterable[Item]],
) -> None:
    items = tuple(Item(key) for key in keys)

    assert ordered(lambda: group_by(read, container(items))) == ordered(lambda: expected(read, items))


@pytest.mark.parametrize(
    ("key", "items"),
    [
        (3, ()),
        (3, (1,)),
        (3, 3),
        (getter(Item, Item.key), (Item(1), Other(2))),
        (getter(Item, Item.key), (3,)),
        (getter(Item, Item.key), (Item.__new__(Item),)),
        ({"a": 1}.__getitem__, ("a", "b")),
        (itemgetter(0), ("ab", "")),
    ],
)
def test_group_by_equals_the_loop_for_any_function(key: Callable[[object], object], items: Iterable[object]) -> None:
    assert ordered(lambda: group_by(key, items)) == ordered(lambda: expected(key, items))


@pytest.mark.parametrize("size", [0, 1, 7, 8, 9, 16, 17, 100, 5_000])
@pytest.mark.parametrize("groups", [1, 3, 5_000])
def test_group_by_keeps_every_item_in_order_at_any_size(size: int, groups: int) -> None:
    source = random.Random(size)
    items = [Item(source.randrange(groups), index) for index in range(size)]
    grouped = group_by(getter(Item, Item.key), items)

    assert type(grouped) is dict
    assert all(type(group) is tuple for group in grouped.values())
    assert list(grouped.items()) == list(expected(lambda item: item.key, items).items())


def test_the_first_of_several_equal_keys_is_kept() -> None:
    keys = [(index % 3, "key") for index in range(30)]

    assert [id(found) for found in group_by(lambda index: keys[index], range(30))] == [id(key) for key in keys[:3]]


def test_each_key_is_hashed_and_compared_as_often_as_in_the_loop() -> None:
    called: list[str] = []

    class Counted:
        def __init__(self, index: int) -> None:
            self.index = index

        def __hash__(self) -> int:
            called.append("hash")

            return self.index % 2

        def __eq__(self, other: object) -> bool:
            called.append("eq")

            return isinstance(other, Counted) and self.index == other.index

    def calls(group: Callable[..., object]) -> list[str]:
        called.clear()
        group(lambda index: Counted(index % 5), range(40))

        return [*called]

    assert calls(group_by) == calls(expected) != []


def test_a_stop_iteration_from_the_function_gets_out() -> None:
    def stops_at_two(item: int) -> int:
        if item == 2:
            raise StopIteration("at two")

        return item

    with pytest.raises(StopIteration, match="at two"):
        group_by(stops_at_two, [1, 2, 3])


@pytest.mark.parametrize("count", [0, 1, 3])
def test_group_by_takes_two_arguments(count: int) -> None:
    with pytest.raises(TypeError, match=rf"group_by\(\) takes exactly 2 arguments \({count} given\)"):
        group_by(*(str, (), 3)[:count])  # type: ignore[arg-type]


def test_group_by_takes_no_keyword_arguments() -> None:
    with pytest.raises(TypeError, match="takes no keyword arguments"):
        group_by(str, items=())  # type: ignore[call-arg]


def test_group_by_may_be_called_from_the_function_it_calls() -> None:
    def depth(item: int) -> int:
        return 1 + max(group_by(depth, (item - 1,))) if item > 0 else 0

    assert group_by(depth, (50, 3, 50)) == {50: (50, 50), 3: (3,)}


def test_the_items_may_change_while_they_are_read() -> None:
    def grouped_by(group: Callable[..., dict[int, tuple[Item, ...]]]) -> list[tuple[int, list[int]]]:
        items = [Item(index, index) for index in range(4)]

        def replaces_every_item(item: Item) -> int:
            items[:] = [Item(index, 10 * index) for index in range(3)]
            gc.collect()

            return item.size % 2

        return [(key, [item.size for item in found]) for key, found in group(replaces_every_item, items).items()]

    assert grouped_by(group_by) == grouped_by(expected) == [(0, [0, 10, 20])]


def test_the_hash_and_the_comparison_of_a_key_may_change_everything() -> None:
    items = list(range(18))
    keys: list[Disruptive] = []
    disrupted: list[int] = []

    def disrupt(key: Disruptive) -> None:
        disrupted.append(key.index)
        keys.clear()
        assert group_by(str, (1, 2, 1)) == {"1": (1, 1), "2": (2,)}
        gc.collect(0)

    def key(item: int) -> Disruptive:
        keys.append(Disruptive(item % 6, disrupt))

        return keys[-1]

    grouped = group_by(key, items)

    assert [(found.index, group) for found, group in grouped.items()] == [
        (index, (index, index + 6, index + 12)) for index in range(6)
    ]
    assert set(disrupted) == set(range(6))


def test_a_finalizer_may_change_everything_in_the_middle() -> None:
    finalized: list[object] = []
    grouped_by_finalizers: list[dict[str, tuple[int, ...]]] = []

    class Finalized:
        def __init__(self, item: Item) -> None:
            self.item = item.key

        def __hash__(self) -> int:
            return hash(self.item) % 4

        def __eq__(self, other: object) -> bool:
            return isinstance(other, Finalized) and hash(self) == hash(other)

        def __del__(self) -> None:
            finalized.append(self.item)
            grouped_by_finalizers.append(group_by(str, (1, 2, 1)))
            gc.collect(0)

            if self.item == 19:
                items[:] = [Item(index) for index in range(24)]

    items = [Item(index) for index in range(40)]
    grouped = group_by(Finalized, items)

    assert [[item.key for item in group] for group in grouped.values()] == [
        list(range(index, 24, 4)) for index in range(4)
    ]
    assert finalized == list(range(4, 24))
    assert grouped_by_finalizers == [{"1": (1, 1), "2": (2,)}] * 20


def test_the_private_dict_may_be_emptied_in_the_middle() -> None:
    released: list[int] = []
    released_early: list[int] = []

    def items() -> Iterator[int]:
        for index in range(40):
            yield index

            for private in holders(made[-1], dict):
                private.clear()

            gc.collect()

        made.clear()
        gc.collect()
        released_early.extend(released)

    def key(item: int) -> Key:
        made.append(Key(item, released, lambda _: None))

        return made[-1]

    made: list[Key] = []
    grouped = group_by(key, items())

    assert [(found.index, group) for found, group in grouped.items()] == [(index, (index,)) for index in range(40)]
    assert released_early == []

    del grouped
    gc.collect()
    assert sorted(released) == list(range(40))


def test_a_key_that_is_found_again_after_an_emptying_raises() -> None:
    keys = [Key(index, [], lambda _: None) for index in range(2)]

    def items() -> Iterator[int]:
        yield from range(4)

        for private in holders(keys[0], dict):
            private.clear()

        yield from range(4, 6)

    with pytest.raises(RuntimeError, match="a key changed while the items were grouped"):
        group_by(lambda item: keys[item % 2], items())


@pytest.mark.parametrize("repeats", [1, 5])
def test_a_key_that_becomes_equal_to_another_raises(repeats: int) -> None:
    first, second = Position(0), Position(1)

    def items() -> Iterator[Position]:
        yield from (first, second) * repeats
        set_field(first, "line", 1)

    with pytest.raises(RuntimeError, match="a key changed while the items were grouped"):
        group_by(lambda item: item, items())


@pytest.mark.parametrize("repeats", [1, 5])
def test_a_key_that_cannot_be_hashed_any_more_raises(repeats: int) -> None:
    changed = Position(0)

    def items() -> Iterator[Position]:
        yield from [changed] * repeats
        set_field(changed, "line", [])

    with pytest.raises(TypeError, match="unhashable"):
        group_by(lambda item: item, items())


@pytest.mark.parametrize("repeats", [1, 5])
def test_a_key_that_changes_and_stays_unlike_the_others_is_allowed(repeats: int) -> None:
    first, second = Position(0), Position(1)

    def items() -> Iterator[Position]:
        yield from (first, second) * repeats
        set_field(first, "line", 9)

    assert group_by(lambda item: item, items()) == {
        Position(9): (first,) * repeats,
        Position(1): (second,) * repeats,
    }


def test_a_foreign_entry_in_the_private_dict_is_not_in_the_result() -> None:
    keys = [Key(index, [], lambda _: None) for index in range(2)]

    def items() -> Iterator[int]:
        yield from range(4)

        for private in holders(keys[0], dict):
            private["foreign"] = "foreign"

    assert group_by(lambda item: keys[item % 2], items()) == {keys[0]: (0, 2), keys[1]: (1, 3)}


def test_what_is_added_to_a_list_of_the_private_dict_is_in_that_group() -> None:
    keys = [Key(index, [], lambda _: None) for index in range(2)]

    def items() -> Iterator[int]:
        yield from range(2)

        for private in holders(keys[0], dict):
            private[keys[0]].append(7)

        yield from range(2, 4)

    assert group_by(lambda item: keys[item % 2], items()) == {keys[0]: (0, 7, 2), keys[1]: (1, 3)}


def test_a_foreign_value_for_a_key_in_the_private_dict_raises() -> None:
    keys = [Key(index, [], lambda _: None) for index in range(2)]

    def items() -> Iterator[int]:
        yield from range(4)

        for private in holders(keys[0], dict):
            private[keys[0]] = "foreign"

        yield 4

    with pytest.raises(SystemError):
        group_by(lambda item: keys[item % 2], items())


@pytest.mark.parametrize("size", [1, 3, 40])
def test_a_dict_that_other_code_kept_is_not_the_result(size: int) -> None:
    kept: list[dict[object, object]] = []

    def keep(_: Key) -> None:
        kept.extend(holders(keys[0], dict))

    keys = [Key(index, [], keep) for index in range(size + 1)]
    grouped = group_by(lambda item: keys[item], range(size + 1))
    half_filled = [seen for seen in kept if any(type(value) is tuple for value in seen.values())]

    assert half_filled != []
    assert all(seen is not grouped for seen in kept)
    assert list(grouped.items()) == [(key, (index,)) for index, key in enumerate(keys)]


@pytest.mark.skipif(
    sys.version_info >= (3, 15),
    reason="functools.partial keeps its arguments until the call has returned",
)
def test_a_dict_that_a_finalizer_kept_is_not_the_result() -> None:
    kept: list[dict[object, object]] = []

    class ReturnsTheKey:
        def __call__(self, item: int) -> Key:
            return keys[item]

        def __del__(self) -> None:
            kept.extend(holders(keys[0], dict))

    def items() -> Iterator[int]:
        yield from range(3)
        group.__setstate__((group_by, (), {}, {}))  # type: ignore[attr-defined]

    keys = [Key(index, [], lambda _: None) for index in range(3)]
    group = partial(group_by, ReturnsTheKey(), items())
    grouped = group()

    assert kept != []
    assert all(seen is not grouped for seen in kept)
    assert list(grouped.items()) == [(key, (index,)) for index, key in enumerate(keys)]


@pytest.mark.parametrize("failing_call", range(1, 30))
def test_a_hash_that_fails_at_any_time_gets_out(failing_call: int) -> None:
    released: list[int] = []
    calls: list[int] = []

    def fails_once(key: Key) -> None:
        calls.append(key.index)

        if len(calls) == failing_call:
            raise ValueError("fails once")

    keys = [Key(index, released, fails_once) for index in range(3)]
    found = outcome(lambda: group_by(lambda item: keys[item % 3], range(15)))

    assert (found == (ValueError, "fails once")) == (len(calls) == failing_call)
    assert len(calls) == min(failing_call, 18)

    del found
    keys.clear()
    gc.collect()
    assert sorted(released) == [0, 1, 2]


@pytest.mark.skipif(
    sys.version_info >= (3, 15),
    reason="functools.partial keeps its arguments until the call has returned",
)
def test_the_caller_may_drop_the_function_and_the_items_in_the_middle() -> None:
    released: list[str] = []

    class Local(Struct, eq=False):
        key: Hashable

    class ReadsTheKey:
        def __call__(self, item: Local) -> Hashable:
            return item.key

        def __del__(self) -> None:
            released.append("function")

    class DropsTheCall:
        def __hash__(self) -> int:
            group.__setstate__((group_by, (), {}, {}))  # type: ignore[attr-defined]
            gc.collect()
            clutter.extend((index, index) for index in range(1_000))
            released_in_the_middle.extend(released)

            return 0

    clutter: list[object] = []
    released_in_the_middle: list[str] = []
    group = partial(
        group_by,
        ReadsTheKey(),
        tuple(Local(index if index > 0 else DropsTheCall()) for index in range(100)),
    )

    assert [len(found) for found in group().values()] == [1] * 100
    assert released_in_the_middle == []
    gc.collect()
    assert released == ["function"]


def test_the_items_may_write_the_field_that_was_just_read() -> None:
    item = Item(None)

    def items() -> Iterator[Item]:
        for index in range(100):
            set_field(item, "key", (index % 7, object))
            yield item
            set_field(item, "key", None)

    assert group_by(getter(Item, Item.key), items()) == {
        (index, object): (item,) * len(range(index, 100, 7)) for index in range(7)
    }


@pytest.mark.skipif(
    bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
    reason="getrefcount is not a reliable probe without the GIL",
)
@READS
@pytest.mark.parametrize("failing", KEYS.values(), ids=KEYS.keys())
@pytest.mark.parametrize("container", [tuple, list])
def test_group_by_releases_what_it_took(
    failing: tuple[object, ...],
    read: Callable[[Item], object],
    container: Callable[[Iterable[Item]], Iterable[Item]],
) -> None:
    keys = [(index, "key") for index in range(20)]
    items = [Item(keys[index % 20]) for index in range(60)]
    failing_items = [*items, *(Item(key) for key in failing)]
    watched = (*keys, *failing_items, *failing, read)

    def rounds() -> None:
        for _ in range(100):
            assert len(group_by(read, container(items))) == 20
            outcome(lambda: group_by(read, container(failing_items)))

    rounds()
    gc.collect()
    before = [sys.getrefcount(each) for each in watched]
    blocks = sys.getallocatedblocks()
    rounds()
    gc.collect()

    assert [sys.getrefcount(each) for each in watched] == before
    assert sys.getallocatedblocks() - blocks < 100
