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

from salix import Struct, count_by, getter, set_field

T = TypeVar("T")
K = TypeVar("K")


class Item(Struct, eq=False):
    key: object


class Position(Struct):
    line: int


class Other(Struct):
    key: object = ()


def expected(key: Callable[[T], K], items: Iterable[T]) -> dict[K, int]:
    counts: dict[K, int] = {}

    for item in items:
        found = key(item)
        counts[found] = counts.get(found, 0) + 1

    return counts


READS = pytest.mark.parametrize(
    "read", [getter(Item, Item.key), lambda item: item.key], ids=["getter", "function"]
)


@pytest.mark.parametrize("items", ITERABLES.values(), ids=ITERABLES.keys())
@pytest.mark.parametrize("key", [type, str, lambda item: None])
def test_count_by_equals_the_loop_for_any_items(
    items: Callable[[], Iterable[object]], key: Callable[[object], object]
) -> None:
    assert ordered(lambda: count_by(key, items())) == ordered(lambda: expected(key, items()))


@READS
@pytest.mark.parametrize("keys", KEYS.values(), ids=KEYS.keys())
@pytest.mark.parametrize("container", [tuple, list, iter])
def test_count_by_equals_the_loop_for_any_keys(
    keys: tuple[object, ...],
    read: Callable[[Item], object],
    container: Callable[[tuple[Item, ...]], Iterable[Item]],
) -> None:
    items = tuple(Item(key) for key in keys)

    assert ordered(lambda: count_by(read, container(items))) == ordered(lambda: expected(read, items))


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
def test_count_by_equals_the_loop_for_any_function(key: Callable[[object], object], items: Iterable[object]) -> None:
    assert ordered(lambda: count_by(key, items)) == ordered(lambda: expected(key, items))


@pytest.mark.parametrize("groups", [1, 2, 7, 8, 9, 16, 17, 300])
@pytest.mark.parametrize("size", range(1, 12))
def test_count_by_counts_groups_of_any_size(size: int, groups: int) -> None:
    items = [index % groups for index in range(size * groups)]

    assert list(count_by(int, items).items()) == [(index, size) for index in range(groups)]


@pytest.mark.parametrize("seed", range(20))
def test_count_by_equals_the_loop_for_groups_of_mixed_sizes(seed: int) -> None:
    source = random.Random(seed)
    items = [Item(int(source.expovariate(0.1))) for _ in range(source.randrange(2_000))]
    counted = count_by(getter(Item, Item.key), items)

    assert type(counted) is dict
    assert all(type(count) is int for count in counted.values())
    assert list(counted.items()) == list(expected(lambda item: item.key, items).items())


def test_the_first_of_several_equal_keys_is_kept() -> None:
    keys = [(index % 3, "key") for index in range(30)]

    assert [id(found) for found in count_by(lambda index: keys[index], range(30))] == [id(key) for key in keys[:3]]


def test_a_key_that_cannot_be_hashed_ends_the_count_at_once() -> None:
    read: list[int] = []

    def key(item: int) -> object:
        read.append(item)

        return [] if item == 2 else item

    with pytest.raises(TypeError, match="unhashable type: 'list'"):
        count_by(key, range(10))

    assert read == [0, 1, 2]


@pytest.mark.skipif(
    bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
    reason="objects are not always released at once without the GIL",
)
def test_a_key_that_was_counted_is_released_before_the_next_item() -> None:
    released: list[int] = []

    def items() -> Iterator[int]:
        for item in range(20):
            yield item
            released_before_the_next.append(len(released))

    released_before_the_next: list[int] = []
    equal = Key(0, [], lambda _: None)

    def key(item: int) -> Key:
        return equal if item == 0 else Key(0, released, lambda _: None)

    assert list(count_by(key, items()).values()) == [20]
    assert released_before_the_next == list(range(20))


def test_a_stop_iteration_from_the_function_gets_out() -> None:
    def stops_at_two(item: int) -> int:
        if item == 2:
            raise StopIteration("at two")

        return item

    with pytest.raises(StopIteration, match="at two"):
        count_by(stops_at_two, [1, 2, 3])


@pytest.mark.parametrize("count", [0, 1, 3])
def test_count_by_takes_two_arguments(count: int) -> None:
    with pytest.raises(TypeError, match=rf"count_by\(\) takes exactly 2 arguments \({count} given\)"):
        count_by(*(str, (), 3)[:count])  # type: ignore[arg-type]


def test_count_by_takes_no_keyword_arguments() -> None:
    with pytest.raises(TypeError, match="takes no keyword arguments"):
        count_by(str, items=())  # type: ignore[call-arg]


def test_count_by_may_be_called_from_the_function_it_calls() -> None:
    def depth(item: int) -> int:
        return 1 + max(count_by(depth, (item - 1,) * 6)) if item > 0 else 0

    assert count_by(depth, (4, 3, 4)) == {4: 2, 3: 1}


def test_the_items_may_change_while_they_are_read() -> None:
    def counted_by(count: Callable[..., dict[int, int]]) -> list[tuple[int, int]]:
        items = [Item(index) for index in range(4)]

        def replaces_every_item(item: Item) -> object:
            items[:] = [Item(10 * index) for index in range(3)]
            gc.collect()

            return item.key

        return list(count(replaces_every_item, items).items())

    assert counted_by(count_by) == counted_by(expected) == [(0, 1), (10, 1), (20, 1)]


def test_the_hash_and_the_comparison_of_a_key_may_change_everything() -> None:
    keys: list[Disruptive] = []
    disrupted: list[int] = []

    def disrupt(key: Disruptive) -> None:
        disrupted.append(key.index)
        keys.clear()
        assert count_by(str, (1, 2, 1, 1, 1, 1)) == {"1": 5, "2": 1}
        gc.collect(0)

    def key(item: int) -> Disruptive:
        keys.append(Disruptive(item % 6, disrupt))

        return keys[-1]

    counted = count_by(key, range(39))

    assert [(found.index, count) for found, count in counted.items()] == [
        (index, 7 if index < 3 else 6) for index in range(6)
    ]
    assert set(disrupted) == set(range(6))


def test_a_finalizer_may_change_everything_in_the_middle() -> None:
    finalized: list[object] = []
    counted_by_finalizers: list[dict[str, int]] = []

    class Finalized:
        def __init__(self, item: Item) -> None:
            self.item = item.key

        def __hash__(self) -> int:
            return hash(self.item) % 4

        def __eq__(self, other: object) -> bool:
            return isinstance(other, Finalized) and hash(self) == hash(other)

        def __del__(self) -> None:
            finalized.append(self.item)
            counted_by_finalizers.append(count_by(str, (1, 2, 1, 1, 1, 1)))
            gc.collect(0)

            if self.item == 19:
                items[:] = [Item(index) for index in range(24)]

    items = [Item(index) for index in range(40)]

    assert list(count_by(Finalized, items).values()) == [6] * 4
    assert finalized[:20] == list(range(4, 24))
    assert counted_by_finalizers == [{"1": 5, "2": 1}] * len(finalized)


@pytest.mark.parametrize("repeats", [1, 3, 12])
def test_the_private_dict_may_be_emptied_in_the_middle(repeats: int) -> None:
    released: list[int] = []
    made: list[Key] = []

    def items() -> Iterator[int]:
        for index in range(40):
            for private in holders(made[-1], dict) if made else ():
                private.clear()

            made.clear()
            gc.collect()
            yield from [index] * repeats

        made.clear()

    def key(item: int) -> Key:
        made.append(made[-1] if made else Key(item, released, lambda _: None))

        return made[-1]

    counted = count_by(key, items())

    assert [(found.index, count) for found, count in counted.items()] == [(39, repeats)]

    del counted
    gc.collect()
    assert sorted(released) == list(range(40))


@pytest.mark.parametrize("line", [1, 9])
@pytest.mark.parametrize("repeats", [3, 5])
def test_a_key_that_changes_after_the_third_time_raises(repeats: int, line: int) -> None:
    first, second = Position(0), Position(1)

    def items() -> Iterator[Position]:
        yield from (first, second) * repeats
        set_field(first, "line", line)

    with pytest.raises(RuntimeError, match="a key changed while the items were counted"):
        count_by(lambda item: item, items())


@pytest.mark.parametrize("line", [1, 9])
@pytest.mark.parametrize("repeats", [1, 2])
def test_a_key_that_changes_before_the_third_time_is_allowed(repeats: int, line: int) -> None:
    first, second = Position(0), Position(1)

    def items() -> Iterator[Position]:
        yield from (first, second) * repeats
        set_field(first, "line", line)

    counted = count_by(lambda item: item, items())

    assert [(id(found), count) for found, count in counted.items()] == [
        (id(first), repeats),
        (id(second), repeats),
    ]


@pytest.mark.parametrize("repeats", [1, 2, 3, 5])
def test_a_key_that_cannot_be_hashed_any_more_raises_after_the_third_time(repeats: int) -> None:
    changed = Position(0)

    def items() -> Iterator[Position]:
        yield from [changed] * repeats
        set_field(changed, "line", [])

    def counted() -> list[tuple[int, int]]:
        return [(id(found), count) for found, count in count_by(lambda item: item, items()).items()]

    if repeats < 3:
        assert counted() == [(id(changed), repeats)]
    else:
        with pytest.raises(TypeError, match="unhashable"):
            counted()


@pytest.mark.parametrize("lines", [(9, 1), (1, 1), (1, 0)])
@pytest.mark.parametrize("changed", [2, 4, 6])
def test_a_key_that_the_result_does_not_hold_may_change(changed: int, lines: tuple[int, int]) -> None:
    keys = [*(Position(index % 2) for index in range(20)), Position(1)]

    def items() -> Iterator[Position]:
        yield from keys

        for index, line in enumerate(lines, changed):
            set_field(keys[index], "line", line)

    counted = count_by(lambda item: item, items())

    assert [(id(found), count) for found, count in counted.items()] == [(id(keys[0]), 10), (id(keys[1]), 11)]


@pytest.mark.parametrize("repeats", [1, 3, 12])
def test_the_private_dict_may_be_emptied_after_the_last_item(repeats: int) -> None:
    keys = [Key(index, [], lambda _: None) for index in range(3)]

    def items() -> Iterator[int]:
        yield from range(repeats * len(keys))

        for private in holders(keys[0], dict):
            private.clear()

    assert count_by(lambda item: keys[item % len(keys)], items()) == {}


def test_a_foreign_entry_in_the_private_dict_is_in_the_result() -> None:
    keys = [Key(index, [], lambda _: None) for index in range(2)]

    def items() -> Iterator[int]:
        yield from range(4)

        for private in holders(keys[0], dict):
            private["foreign"] = "foreign"

    assert count_by(lambda item: keys[item % 2], items()) == {keys[0]: 2, keys[1]: 2, "foreign": "foreign"}


@pytest.mark.parametrize("value", [0, 1, -1, -5, 7, 10**6, -(10**6), 10**30, -(10**30), sys.maxsize, -sys.maxsize - 1, True, "foreign", 1.5, None])
@pytest.mark.parametrize("before", [1, 2, 12])
def test_a_foreign_value_for_a_key_in_the_private_dict_does_not_crash(before: int, value: object) -> None:
    keys = [Key(index, [], lambda _: None) for index in range(2)]

    def items() -> Iterator[int]:
        yield from range(before)

        for private in holders(keys[0], dict):
            private[keys[0]] = value

        yield from range(12)

    counted = outcome(lambda: count_by(lambda item: keys[item % 2], items()))

    match counted:
        case dict():
            assert list(counted) == keys
            assert isinstance(value, int)
            assert value < 0 or counted[keys[1]] == before // 2 + 6
            assert type(counted[keys[0]]) is int
        case (error, _):
            assert type(value) is not int or value < 0 or value == 10**30
            assert error in (TypeError, OverflowError, RuntimeError)


@pytest.mark.parametrize("size", [1, 3, 40])
@pytest.mark.parametrize("repeats", [1, 2, 12])
def test_a_dict_that_other_code_kept_is_not_the_result(size: int, repeats: int) -> None:
    kept: list[dict[object, object]] = []

    def keep(_: Key) -> None:
        kept.extend(holders(keys[0], dict))

    keys = [Key(index, [], keep) for index in range(size + 1)]
    counted = count_by(lambda item: keys[item % len(keys)], range(repeats * len(keys)))

    assert kept != []
    assert all(seen is not counted for seen in kept)
    assert list(counted.items()) == [(key, repeats) for key in keys]


@pytest.mark.skipif(
    sys.version_info >= (3, 15),
    reason="functools.partial keeps its arguments until the call has returned",
)
def test_a_dict_that_a_finalizer_kept_is_not_the_result() -> None:
    kept: list[dict[object, object]] = []

    class ReturnsTheKey:
        def __call__(self, item: int) -> Key:
            return keys[item % 3]

        def __del__(self) -> None:
            kept.extend(holders(keys[0], dict))

    def items() -> Iterator[int]:
        yield from range(12)
        count.__setstate__((count_by, (), {}, {}))  # type: ignore[attr-defined]

    keys = [Key(index, [], lambda _: None) for index in range(3)]
    count = partial(count_by, ReturnsTheKey(), items())
    counted = count()

    assert kept != []
    assert all(seen is not counted for seen in kept)
    assert list(counted.items()) == [(key, 4) for key in keys]


def test_the_private_dict_may_be_emptied_in_the_last_step() -> None:
    released: list[int] = []
    last_step: list[bool] = []

    def empty(key: Key) -> None:
        if last_step:
            for private in holders(key, dict):
                private.clear()

            clutter.extend(bytes(size) for size in range(100))

    def items() -> Iterator[int]:
        yield from range(100)
        last_step.append(True)

    clutter: list[bytes] = []

    assert len(count_by(lambda item: Key(item % 10, released, empty), items())) <= 1
    gc.collect()
    assert sorted(released) == sorted([*range(10)] * 10)


@pytest.mark.parametrize("failing_call", range(1, 30))
def test_a_hash_that_fails_at_any_time_gets_out(failing_call: int) -> None:
    released: list[int] = []
    calls: list[int] = []

    def fails_once(key: Key) -> None:
        calls.append(key.index)

        if len(calls) == failing_call:
            raise ValueError("fails once")

    keys = [Key(index, released, fails_once) for index in range(3)]
    found = outcome(lambda: count_by(lambda item: keys[item % 3], range(15)))

    assert (found == (ValueError, "fails once")) == (len(calls) == failing_call)
    assert len(calls) == min(failing_call, 24)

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
            count.__setstate__((count_by, (), {}, {}))  # type: ignore[attr-defined]
            gc.collect()
            clutter.extend((index, index) for index in range(1_000))
            released_in_the_middle.extend(released)

            return 0

    clutter: list[object] = []
    released_in_the_middle: list[str] = []
    count = partial(
        count_by,
        ReadsTheKey(),
        tuple(Local(index if index > 0 else DropsTheCall()) for index in range(100)),
    )

    assert list(count().values()) == [1] * 100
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

    assert count_by(getter(Item, Item.key), items()) == {
        (index, object): len(range(index, 100, 7)) for index in range(7)
    }


@pytest.mark.skipif(
    bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
    reason="getrefcount is not a reliable probe without the GIL",
)
@READS
@pytest.mark.parametrize("failing", KEYS.values(), ids=KEYS.keys())
@pytest.mark.parametrize("container", [tuple, list])
def test_count_by_releases_what_it_took(
    failing: tuple[object, ...],
    read: Callable[[Item], object],
    container: Callable[[Iterable[Item]], Iterable[Item]],
) -> None:
    keys = [(index, "key") for index in range(20)]
    items = [Item(keys[index % 20]) for index in range(160)]
    failing_items = [*items, *(Item(key) for key in failing)]
    watched = (*keys, *failing_items, *failing, read)

    def rounds() -> None:
        for _ in range(100):
            assert len(count_by(read, container(items))) == 20
            outcome(lambda: count_by(read, container(failing_items)))

    rounds()
    gc.collect()
    before = [sys.getrefcount(each) for each in watched]
    blocks = sys.getallocatedblocks()
    rounds()
    gc.collect()

    assert [sys.getrefcount(each) for each in watched] == before
    assert sys.getallocatedblocks() - blocks < 100
