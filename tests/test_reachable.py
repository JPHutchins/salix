import gc
import random
import sys
import sysconfig
from collections.abc import Callable, Iterable, Iterator
from functools import partial
from typing import TypeVar

import pytest

from salix import Struct, getter, reachable, set_field

T = TypeVar("T")


class Node(Struct, eq=False):
    name: str
    children: Iterable["Node"] = ()


class Other(Struct):
    children: object = ()


class Interrupted(BaseException):
    pass


class Sequence:
    def __init__(self, *values: object) -> None:
        self.values = values

    def __getitem__(self, index: int) -> object:
        return self.values[index]


class DerivedTuple(tuple[object, ...]):
    __slots__ = ()

    def __iter__(self) -> Iterator[str]:
        return iter(("derived",))


class DerivedSet(set[object]):
    def __iter__(self) -> Iterator[object]:
        return iter(("derived",))


class DerivedFrozenset(frozenset[object]):
    def __iter__(self) -> Iterator[object]:
        return iter(("derived",))


class StopsInIter:
    def __iter__(self) -> Iterator[object]:
        raise StopIteration("from __iter__")


class FailsInNext:
    def __init__(self, error: BaseException) -> None:
        self.error = error
        self.left = 2

    def __iter__(self) -> "FailsInNext":
        return self

    def __next__(self) -> int:
        if self.left == 0:
            raise self.error

        self.left -= 1

        return self.left


class RefusesALengthHint:
    def __iter__(self) -> Iterator[int]:
        return iter((1, 2))

    def __length_hint__(self) -> int:
        raise RuntimeError("the length hint was asked for")


class FailsToHash:
    def __hash__(self) -> int:
        raise ValueError("the hash fails")


class FailsToCompare:
    def __hash__(self) -> int:
        return hash("root")

    def __eq__(self, other: object) -> bool:
        raise ValueError("the comparison fails")


def finds_one_then_fails() -> Iterator[object]:
    yield 1
    yield []
    raise KeyError("after an unhashable item")


def expected(
    successors: Callable[[T], Iterable[T]], roots: Iterable[T]
) -> frozenset[T]:
    seen = set(roots)
    waiting = [*seen]

    while waiting:
        for found in successors(waiting.pop()):
            if found not in seen:
                seen.add(found)
                waiting.append(found)

    return frozenset(seen)


def outcome(run: Callable[[], T]) -> T | tuple[type[BaseException], str]:
    try:
        return run()
    except BaseException as error:  # noqa: BLE001
        return type(error), str(error)


FOUND = {
    "empty": lambda: (),
    "a tuple": lambda: (1, 2),
    "a tuple with equal items": lambda: (1, True, 1.0, "root"),
    "a list": lambda: [1, 2],
    "a set": lambda: {1, 2},
    "a string": lambda: "ab",
    "a dict": lambda: {"a": 1},
    "a generator": lambda: (value for value in (1, 2)),
    "a sequence": lambda: Sequence(1, 2),
    "a derived tuple": lambda: DerivedTuple((1, 2)),
    "no length hint": RefusesALengthHint,
    "not iterable": lambda: 3,
    "None": lambda: None,
    "unhashable in a tuple": lambda: (1, [], 2),
    "unhashable in a list": lambda: [1, [], 2],
    "an unhashable item before an error": finds_one_then_fails,
    "an error from __hash__": lambda: (1, FailsToHash()),
    "an error from __eq__": lambda: (1, FailsToCompare()),
    "StopIteration from __iter__": StopsInIter,
    "StopIteration from __next__": lambda: FailsInNext(StopIteration("ends")),
    "an error from __next__": lambda: FailsInNext(ValueError("fails")),
    "an interrupt from __next__": lambda: FailsInNext(Interrupted("stops")),
}


@pytest.mark.parametrize("found", FOUND.values(), ids=FOUND.keys())
def test_reachable_equals_the_loop_for_any_successors(found: Callable[[], Iterable[object]]) -> None:
    def successors(item: object) -> Iterable[object]:
        return found() if item == "root" else ()

    roots: tuple[object, ...] = ("root",)

    assert outcome(lambda: reachable(successors, roots)) == outcome(lambda: expected(successors, roots))


@pytest.mark.parametrize("roots", FOUND.values(), ids=FOUND.keys())
def test_reachable_equals_the_loop_for_any_roots(roots: Callable[[], Iterable[object]]) -> None:
    def successors(item: object) -> Iterable[object]:
        return ("root",)

    assert outcome(lambda: reachable(successors, roots())) == outcome(lambda: expected(successors, roots()))


@pytest.mark.parametrize("container", [tuple, list, set, iter])
@pytest.mark.parametrize("seed", range(20))
def test_reachable_equals_the_loop_on_any_graph(
    seed: int, container: Callable[[tuple[int, ...]], Iterable[int]]
) -> None:
    source = random.Random(seed)
    size = source.randrange(1, 60)
    graph = {
        item: tuple(source.randrange(size) for _ in range(source.randrange(5))) for item in range(size)
    }
    roots = tuple(source.randrange(size) for _ in range(source.randrange(1, 4)))

    def successors(item: int) -> Iterable[int]:
        return container(graph[item])

    reached = reachable(successors, container(roots))

    assert type(reached) is frozenset
    assert reached == expected(graph.__getitem__, roots) == reachable(graph.__getitem__, roots)
    assert hash(reached) == hash(frozenset(list(reached)))


@pytest.mark.parametrize("read", [getter(Node, Node.children), lambda node: node.children], ids=["getter", "function"])
def test_reachable_follows_the_field_of_a_struct_through_a_cycle(read: Callable[[Node], Iterable[Node]]) -> None:
    leaf = Node("leaf")
    middle = Node("middle", [leaf, leaf])
    root = Node("root", (middle, leaf))
    unreachable = Node("unreachable", (root,))
    set_field(leaf, "children", (root,))

    assert reachable(read, (middle,)) == frozenset({root, middle, leaf})
    assert unreachable not in reachable(read, (root,))


@pytest.mark.parametrize(
    ("successors", "roots"),
    [
        (3, ()),
        (3, (1,)),
        (getter(Node, Node.children), (Node("a", (Other(),)),)),  # type: ignore[arg-type]
        (getter(Node, Node.children), (3,)),
        (getter(Node, Node.children), (Node.__new__(Node),)),
        ({"a": ("b",)}.__getitem__, ("a",)),
        ({"a": ("b",)}.get, ("a",)),
    ],
)
def test_reachable_equals_the_loop_for_any_function(
    successors: Callable[[object], Iterable[object]], roots: Iterable[object]
) -> None:
    assert outcome(lambda: reachable(successors, roots)) == outcome(lambda: expected(successors, roots))


def test_a_set_is_refused_as_an_item_even_when_an_equal_frozenset_was_found() -> None:
    roots: tuple[object, ...] = (frozenset({1}),)

    def finds_a_set(item: object) -> tuple[object, ...]:
        return ({1},)

    assert expected(finds_a_set, roots) == frozenset(roots)

    with pytest.raises(TypeError, match="set"):
        reachable(finds_a_set, roots)


@pytest.mark.parametrize("roots", [DerivedSet({1}), DerivedFrozenset({1})])
def test_the_iter_of_a_set_subclass_gives_the_roots(roots: Iterable[object]) -> None:
    assert expected(lambda _: (), roots) == frozenset({1})
    assert reachable(lambda _: (), roots) == frozenset({"derived"})


@pytest.mark.parametrize("container", [set, frozenset, dict.fromkeys])
def test_roots_that_store_their_hashes_are_hashed_again(
    container: Callable[[Iterable[object]], Iterable[object]],
) -> None:
    hashed: list[object] = []

    class Counted:
        def __hash__(self) -> int:
            hashed.append(self)

            return 0

    root = Counted()
    roots = container((root,))
    hashed.clear()

    assert expected(lambda _: (), roots) == frozenset(roots)
    assert hashed == []
    assert reachable(lambda _: (), roots) == frozenset(roots)
    assert hashed == [root]


def test_a_stop_iteration_from_the_function_gets_out() -> None:
    def stops_at_two(item: int) -> tuple[int, ...]:
        if item == 2:
            raise StopIteration("at two")

        return (item + 1,)

    with pytest.raises(StopIteration, match="at two"):
        reachable(stops_at_two, (0,))


@pytest.mark.parametrize("count", [0, 1, 3])
def test_reachable_takes_two_arguments(count: int) -> None:
    with pytest.raises(TypeError, match=rf"reachable\(\) takes exactly 2 arguments \({count} given\)"):
        reachable(*(tuple, (), 3)[:count])  # type: ignore[arg-type]


def test_reachable_takes_no_keyword_arguments() -> None:
    with pytest.raises(TypeError, match="takes no keyword arguments"):
        reachable(tuple, roots=())  # type: ignore[call-arg]


def test_the_function_is_called_once_for_each_item() -> None:
    called: list[int] = []

    def successors(item: int) -> list[int]:
        called.append(item)

        return [(item * 2) % 50, (item + 7) % 50, item]

    reached = reachable(successors, [0, 0, 1])

    assert len(reached) == 50
    assert sorted(called) == sorted(reached)


def test_a_long_chain_does_not_use_the_c_stack() -> None:
    length = 1_000_000

    assert len(reachable(lambda item: (item + 1,) if item + 1 < length else (), (0,))) == length


def test_reachable_may_be_called_from_the_function_it_calls() -> None:
    def successors(item: int) -> Iterable[int]:
        return reachable(lambda _: (), (item + 1,)) if item < 50 else ()

    assert reachable(successors, (0,)) == frozenset(range(51))


def test_the_function_may_change_what_it_returned() -> None:
    found: list[int] = []

    def successors(item: int) -> list[int]:
        found.clear()
        found.extend((item + 1, item + 2) if item < 100 else ())
        gc.collect()

        return found

    assert reachable(successors, (0,)) == frozenset(range(102))


def test_a_list_may_change_while_it_is_read() -> None:
    class Changing:
        def __init__(self, index: int, change: Callable[[], None] | None = None) -> None:
            self.index = index
            self.change = change

        def __hash__(self) -> int:
            change, self.change = self.change, None

            if change is not None:
                change()

            return self.index

        def __eq__(self, other: object) -> bool:
            return isinstance(other, Changing) and self.index == other.index

    def indices_found_by(walk: Callable[..., frozenset[Changing]]) -> list[int]:
        found: list[Changing] = []

        def replace_every_item() -> None:
            found[:] = [Changing(3), Changing(4)]
            gc.collect()

        found.extend((Changing(1, replace_every_item), Changing(2)))

        return sorted(item.index for item in walk(lambda item: () if item.index else found, (Changing(0),)))

    assert indices_found_by(reachable) == indices_found_by(expected) == [0, 1, 4]


class Disruptive:
    def __init__(self, index: int, disrupt: Callable[["Disruptive"], None]) -> None:
        self.index = index
        self.disrupt = disrupt

    def __hash__(self) -> int:
        self.disrupt(self)

        return 0

    def __eq__(self, other: object) -> bool:
        self.disrupt(self)

        return isinstance(other, Disruptive) and self.index == other.index


def test_the_hash_and_the_comparison_of_an_item_may_change_everything() -> None:
    found: list[Disruptive] = []
    disrupted: list[int] = []

    def disrupt(item: Disruptive) -> None:
        disrupted.append(item.index)
        found.clear()
        assert reachable(lambda _: (), (1, 2)) == frozenset({1, 2})
        gc.collect(0)

    def successors(item: Disruptive) -> list[Disruptive]:
        found.append(Disruptive((item.index + 1) % 20, disrupt))

        return found

    reached = reachable(successors, (Disruptive(0, disrupt),))

    assert sorted(item.index for item in reached) == list(range(20))
    assert set(disrupted) == set(range(20))


def test_a_finalizer_may_change_everything_in_the_middle() -> None:
    finalized: list[int] = []
    reached_by_finalizers: list[frozenset[int]] = []

    class Finalized(list[int]):
        def __del__(self) -> None:
            finalized.append(self[0])
            self.clear()
            reached_by_finalizers.append(reachable(lambda _: (), (1, 2)))
            gc.collect(0)

    def successors(index: int) -> Iterable[int]:
        assert index == 0 or finalized

        return Finalized((index + 1, index + 2)) if index < 50 else ()

    assert reachable(successors, (0,)) == frozenset(range(52))
    assert sorted(finalized) == list(range(1, 51))
    assert reached_by_finalizers == [frozenset({1, 2})] * 50


def private_sets(item: object) -> list[set[object]]:
    return [holder for holder in gc.get_referrers(item) if type(holder) is set]


def test_the_iterator_may_drop_the_items_that_wait() -> None:
    walked: list[int] = []
    released: list[int] = []

    class Item:
        def __init__(self, index: int) -> None:
            self.index = index

        def __del__(self) -> None:
            released.append(self.index)

    def successors(item: Item) -> Iterator[Item]:
        walked.append(item.index)

        if item.index == 0:
            for index in range(1, 40):
                found = Item(index)

                yield found

            for private in private_sets(found):
                private.clear()

            del found
            gc.collect()
            assert released == []

    assert reachable(successors, (Item(0),)) == frozenset()
    gc.collect()
    assert sorted(walked) == sorted(released) == list(range(40))


@pytest.mark.parametrize("read", ["getter", "function"])
def test_the_private_set_may_be_emptied_in_the_middle(read: str) -> None:
    released: list[int] = []

    class Item(Struct, eq=False):
        index: int
        children: Iterable["Item"] = ()

        def __del__(self) -> None:
            released.append(self.index)

    class Emptying:
        def __init__(self, item: object) -> None:
            self.item = item

        def __iter__(self) -> Iterator[Item]:
            for private in private_sets(self.item):
                private.clear()

            self.item = None
            gc.collect()

            return iter(())

    def new_items() -> Iterator[Item]:
        for index in range(40):
            item = Item(index)
            set_field(item, "children", Emptying(item))

            yield item

    successors: Callable[[Item], Iterable[Item]] = (
        getter(Item, Item.children) if read == "getter" else lambda item: item.children
    )

    assert reachable(successors, new_items()) == frozenset()
    gc.collect()
    assert sorted(released) == list(range(40))


def test_the_private_set_may_be_emptied_by_the_hash_of_the_item_that_is_looked_up() -> None:
    released: list[tuple[int, bool]] = []

    class Key:
        def __init__(self, index: int, emptying: bool) -> None:
            self.index = index
            self.emptying = emptying

        def __hash__(self) -> int:
            for private in private_sets(self) if self.emptying else ():
                private.clear()

            return self.index

        def __eq__(self, other: object) -> bool:
            return isinstance(other, Key) and (self.index, self.emptying) == (other.index, not other.emptying)

        def __del__(self) -> None:
            released.append((self.index, self.emptying))

    graph = {Key(index, False): () for index in range(40)}

    assert reachable(graph.__getitem__, (Key(index, True) for index in range(40))) == frozenset()
    assert sorted(released) == [(index, True) for index in range(40)]


def test_the_caller_may_drop_the_function_and_the_roots_in_the_middle() -> None:
    class Local(Struct, eq=False):
        index: int
        children: Iterable["Local"] = ()

        def __hash__(self) -> int:
            if self.index == 0:
                walk.__setstate__((reachable, (), {}, {}))  # type: ignore[attr-defined]
                gc.collect()
                clutter.extend(getter(Node, Node.name) for _ in range(1_000))
                clutter.extend((index, index) for index in range(1_000))

            return self.index

    clutter: list[object] = []
    walk = partial(
        reachable,
        getter(Local, Local.children),
        tuple(Local(index, (Local(index + 100),)) for index in range(100)),
    )

    assert sorted(item.index for item in walk()) == list(range(200))


@pytest.mark.skipif(
    bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
    reason="getrefcount is not a reliable probe without the GIL",
)
@pytest.mark.parametrize("failing", FOUND.values(), ids=FOUND.keys())
@pytest.mark.parametrize("read", [getter(Node, Node.children), lambda node: node.children], ids=["getter", "function"])
def test_reachable_releases_what_it_took(
    failing: Callable[[], object], read: Callable[[Node], Iterable[Node]]
) -> None:
    leaves = tuple(Node("leaf") for _ in range(40))
    root = Node("root", (*leaves, *leaves))
    others = Node("others", [*leaves])
    watched = (root, others, *leaves, root.children, others.children, read)

    def rounds() -> None:
        for _ in range(100):
            assert len(reachable(read, (root, others))) == 42
            outcome(lambda: reachable(read, [root, Node("failing", failing())]))  # type: ignore[arg-type]
            outcome(lambda: reachable(read, (root, others, *leaves, [])))  # type: ignore[arg-type]

    rounds()
    gc.collect()
    before = [sys.getrefcount(each) for each in watched]
    blocks = sys.getallocatedblocks()
    rounds()
    gc.collect()

    assert [sys.getrefcount(each) for each in watched] == before
    assert sys.getallocatedblocks() - blocks < 100
