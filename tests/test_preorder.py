import copy
import gc
import pickle
import random
import signal
import sys
import sysconfig
import weakref
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from functools import partial
from itertools import chain, islice
from typing import Any, TypeVar

import pytest
from hostile import ITERABLES, Interrupted, outcome
from platforms import (
    drops_a_million_nested_objects,
    interrupts_a_call_into_c,
    recurses_through_c_until_recursion_error,
)

from salix import Struct, getter, preorder, set_field

T = TypeVar("T")
A_MILLION = 1_000_000
MORE_ITEMS_THAN_ANY_FINITE_TREE_HERE = 10_000


class Node(Struct, eq=False, weakref=True):
    name: object
    children: Iterable[Any] = ()


class Other(Struct):
    children: object = ()


def expected(children: Callable[[T], Iterable[T]], root: T) -> Iterator[T]:
    yield root

    for child in children(root):
        yield from expected(children, child)


def bounded(walk: Iterator[T]) -> Iterator[T]:
    return islice(walk, MORE_ITEMS_THAN_ANY_FINITE_TREE_HERE)


def walked(walk: Iterator[T]) -> tuple[list[T], object, object, list[T]]:
    found: list[T] = []

    def collect() -> None:
        for item in bounded(walk):
            found.append(item)

    try:
        collect()
    except BaseException as error:  # noqa: BLE001
        return (
            found,
            (type(error), str(error).replace("generator", "preorder")),
            (type(error.__cause__), str(error.__cause__), error.__cause__ is error.__context__),
            list(bounded(walk)),
        )

    return found, None, None, list(bounded(walk))


@pytest.mark.parametrize("found", ITERABLES.values(), ids=ITERABLES.keys())
def test_preorder_equals_the_generator_for_any_children(found: Callable[[], Iterable[object]]) -> None:
    def children(item: object) -> Iterable[object]:
        return found() if item == "root" else ("root",) if item == "above" else ()

    assert walked(preorder(children, "above")) == walked(expected(children, "above"))


@pytest.mark.parametrize("container", [tuple, list, iter, lambda items: (item for item in items)])
@pytest.mark.parametrize("seed", range(20))
def test_preorder_equals_the_generator_on_any_tree(
    seed: int, container: Callable[[tuple[int, ...]], Iterable[int]]
) -> None:
    source = random.Random(seed)
    size = source.randrange(1, 200)
    parents = {item: source.randrange(max(0, item - 9), item) for item in range(1, size)}
    tree = {item: tuple(child for child, parent in parents.items() if parent == item) for item in range(size)}

    def children(item: int) -> Iterable[int]:
        return container(tree[item])

    assert list(bounded(preorder(children, 0))) == list(expected(children, 0))
    assert sorted(bounded(preorder(children, 0))) == list(range(size))


@pytest.mark.parametrize("container", [tuple, list, iter])
@pytest.mark.parametrize("read", [getter(Node, Node.children), lambda node: node.children], ids=["getter", "function"])
def test_preorder_walks_the_field_of_a_struct(
    read: Callable[[Node], Iterable[Node]], container: Callable[[tuple[Node, ...]], Iterable[Node]]
) -> None:
    leaf = Node("leaf")
    middle = Node("middle", container((leaf, leaf)))

    assert list(bounded(preorder(read, Node("root", container((middle, leaf))))))[1:] == [middle, leaf, leaf, leaf]


@pytest.mark.parametrize(
    ("children", "root"),
    [
        (3, 1),
        (getter(Node, Node.children), 3),
        (getter(Node, Node.children), Other()),
        (getter(Node, Node.children), Node("root", (Node("child"), Other()))),
        (getter(Node, Node.children), Node.__new__(Node)),
        ({"a": ("b",)}.__getitem__, "a"),
        ({"a": ("b",)}.get, "a"),
    ],
)
def test_preorder_equals_the_generator_for_any_function(
    children: Callable[[object], Iterable[object]], root: object
) -> None:
    assert walked(preorder(children, root)) == walked(expected(children, root))


@pytest.mark.parametrize("seed", range(300))
def test_preorder_equals_the_generator_while_the_children_change(seed: int) -> None:
    def history(make: Callable[[Callable[[int], Iterable[int]], int], Iterator[int]]) -> list[object]:
        source = random.Random(seed)
        tree: list[list[int]] = [[] for _ in range(12)]
        events: list[object] = []

        for item in range(1, 12):
            tree[source.randrange(item)].append(item)

        def change() -> None:
            siblings = tree[source.randrange(12)]
            source.choice(
                (
                    lambda: siblings.append(source.randrange(12)),
                    lambda: siblings.insert(0, source.randrange(12)),
                    lambda: siblings.pop(0) if siblings else None,
                    lambda: siblings.pop() if siblings else None,
                    lambda: siblings.clear() if source.random() < 0.3 else None,
                    lambda: None,
                )
            )()

        def changing(item: int) -> Iterator[int]:
            for child in tree[item]:
                change()

                yield child

        def fails(item: int) -> Iterable[int]:
            raise source.choice((ValueError, KeyError, StopIteration))(item)

        def children(item: int) -> Iterable[int]:
            events.append(("children", item))
            change()

            if source.random() < 0.1:
                events.append(outcome(lambda: next(walk))[0])  # type: ignore[index]

            return source.choices(
                (tree.__getitem__, lambda item: tuple(tree[item]), lambda item: iter(tree[item]), changing, fails),
                (60, 15, 10, 14, 1),
            )[0](item)

        walk = make(children, 0)

        def take() -> None:
            for item in islice(walk, 100):
                events.append(item)
                change()

        events.append(str(outcome(take)).replace("generator", "preorder"))

        return events

    assert history(preorder) == history(expected)


def test_the_function_is_called_when_the_next_item_is_asked_for() -> None:
    called: list[int] = []

    def children(item: int) -> tuple[int, ...]:
        called.append(item)

        return {0: (1, 3), 1: (2,)}.get(item, ())

    walk = preorder(children, 0)

    assert called == []
    assert [(next(walk), list(called)) for _ in range(4)] == [(0, []), (1, [0]), (2, [0, 1]), (3, [0, 1, 2])]
    assert list(islice(walk, 1)) == []
    assert called == [0, 1, 2, 3]
    assert list(islice(walk, 1)) == []
    assert called == [0, 1, 2, 3]


def test_the_iterator_of_the_children_is_read_one_item_at_a_time() -> None:
    read: list[int] = []

    def ten_children() -> Iterator[int]:
        for child in range(10):
            read.append(child)

            yield child

    assert list(islice(preorder(lambda item: ten_children() if item == -1 else (), -1), 4)) == [-1, 0, 1, 2]
    assert read == [0, 1, 2]


def test_a_cycle_makes_the_walk_endless() -> None:
    root = Node("root")
    child = Node("child", (root,))
    set_field(root, "children", [child])

    assert list(islice(preorder(getter(Node, Node.children), root), 7)) == [root, child, root, child, root, child, root]


@interrupts_a_call_into_c
def test_a_signal_ends_an_endless_walk_that_runs_no_python() -> None:
    def interrupt_the_walk(*_: object) -> None:
        if outcome(lambda: next(walk)) == (ValueError, "preorder already executing"):
            raise Interrupted

        signal.setitimer(signal.ITIMER_REAL, 0.001)

    root = Node("root")
    set_field(root, "children", (root,))
    walk = preorder(getter(Node, Node.children), root)
    handler = signal.signal(signal.SIGALRM, interrupt_the_walk)

    try:
        with pytest.raises(Interrupted):
            signal.setitimer(signal.ITIMER_REAL, 0.001)
            deque(islice(walk, 10 * A_MILLION), maxlen=0)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, handler)

    assert list(islice(walk, 1)) == []


class StopsInIter:
    def __iter__(self) -> Iterator[object]:
        raise StopIteration("stops")


def stops(item: object) -> Iterable[object]:
    raise StopIteration("stops")


@pytest.mark.parametrize("children", [stops, lambda _: StopsInIter()], ids=["children", "__iter__"])
def test_a_stop_iteration_does_not_end_the_walk_silently(children: Callable[[object], Iterable[object]]) -> None:
    walk = preorder(lambda item: children(item) if item == 1 else (1, 2), 0)

    assert [next(walk), next(walk)] == [0, 1]

    with pytest.raises(RuntimeError, match=r"^preorder raised StopIteration$") as raised:
        next(walk)

    assert type(raised.value.__cause__) is StopIteration
    assert raised.value.__cause__.args == ("stops",)
    assert raised.value.__cause__.__traceback__ is not None
    assert raised.value.__context__ is raised.value.__cause__
    assert list(islice(walk, 1)) == []


def test_a_stop_iteration_is_the_context_of_its_error_inside_a_handler() -> None:
    walk = preorder(stops, 0)
    next(walk)

    try:
        raise KeyError("handled")
    except KeyError as handled:
        with pytest.raises(RuntimeError) as raised:
            next(walk)

        assert raised.value.__context__ is raised.value.__cause__
        assert raised.value.__context__.__context__ is handled


@pytest.mark.parametrize("count", [0, 1, 3])
def test_preorder_takes_two_arguments(count: int) -> None:
    with pytest.raises(TypeError, match=rf"preorder\(\) takes exactly 2 arguments \({count} given\)"):
        preorder(*(tuple, (), 3)[:count])  # type: ignore[call-arg, arg-type]


def test_preorder_takes_no_keyword_arguments() -> None:
    with pytest.raises(TypeError, match="takes no keyword arguments"):
        preorder(tuple, root=())  # type: ignore[call-arg]


def test_a_walk_is_only_an_iterator() -> None:
    walk = preorder(tuple, ())

    assert iter(walk) is walk
    assert type(walk).__name__ == "_Preorder"

    with pytest.raises(TypeError, match="cannot create"):
        type(walk)()

    with pytest.raises(TypeError, match="cannot pickle"):
        copy.copy(walk)

    for protocol in range(pickle.HIGHEST_PROTOCOL + 1):
        with pytest.raises(TypeError, match="cannot pickle"):
            pickle.dumps(walk, protocol)


@pytest.mark.parametrize("container", [tuple, list, iter])
def test_a_deep_walk_does_not_use_the_c_stack(container: Callable[[tuple[int, ...]], Iterable[int]]) -> None:
    walk = preorder(lambda item: container((item + 1, -1) if 0 <= item < A_MILLION else ()), 0)

    assert deque(islice(walk, A_MILLION + 1), maxlen=1) == deque([A_MILLION])
    assert next(walk) == -1

    del walk


@drops_a_million_nested_objects
@pytest.mark.parametrize("container", [tuple, list])
def test_a_deep_walk_may_be_the_last_owner_of_the_tree(container: Callable[[tuple[Any, ...]], Any]) -> None:
    root = container(())

    for _ in range(A_MILLION):
        root = container((root,))

    walk = preorder(lambda item: item, root)
    del root

    assert deque(islice(walk, A_MILLION + 1), maxlen=1) == deque([container(())])

    del walk


def tuple_in_python(items: Iterable[Any]) -> tuple[Any, ...]:
    return (*items,)


def nested_as_roots(children: Callable[[Any], Iterable[Any]]) -> Iterator[Any]:
    walk: Iterator[Any] = preorder(children, ())

    for _ in range(A_MILLION):
        walk = preorder(children, walk)

    return walk


@drops_a_million_nested_objects
def test_walks_that_are_nested_as_roots_are_dropped_without_the_c_stack() -> None:
    walk = nested_as_roots(tuple)

    del walk


@recurses_through_c_until_recursion_error
@pytest.mark.parametrize("children", [tuple, partial(tuple), tuple_in_python])
def test_walks_that_are_nested_as_roots_raise_a_recursion_error(children: Callable[[Any], Iterable[Any]]) -> None:
    walk = nested_as_roots(children)
    next(walk)

    with pytest.raises(RecursionError):
        next(walk)

    assert list(islice(walk, 1)) == []


@recurses_through_c_until_recursion_error
def test_walks_that_are_nested_as_children_raise_a_recursion_error() -> None:
    leaf = Node("leaf")
    children = getter(Node, Node.children)
    walk = preorder(children, leaf)

    for _ in range(A_MILLION):
        walk = preorder(children, Node("node", chain((leaf,), walk)))
        next(walk)
        next(walk)

    with pytest.raises(RecursionError):
        next(walk)

    assert list(islice(walk, 1)) == []


def test_a_walk_may_be_made_by_the_function_it_calls() -> None:
    def children(item: int) -> Iterable[int]:
        return islice(preorder(children, item + 1), 2) if item < 9 else ()

    assert list(islice(preorder(children, 0), 200)) == list(islice(expected(children, 0), 200))


def test_the_function_may_not_advance_the_walk() -> None:
    refused: list[object] = []

    def children(item: int) -> tuple[int, ...]:
        refused.append(outcome(lambda: next(walk)))

        return (1, 2) if item == 0 else ()

    walk = preorder(children, 0)

    assert list(bounded(walk)) == [0, 1, 2]
    assert refused == [(ValueError, "preorder already executing")] * 3

    walk = preorder(lambda _: next(walk), 0)

    assert next(walk) == 0

    with pytest.raises(ValueError, match=r"^preorder already executing$"):
        next(walk)

    assert list(islice(walk, 1)) == []


def test_finalizers_may_change_everything_in_the_middle() -> None:
    finalized: list[int] = []
    refused: list[object] = []

    class Finalized(list[int]):
        def __del__(self) -> None:
            finalized.append(self[0])
            self.clear()
            refused.append(outcome(lambda: next(walk)))
            gc.collect(0)

    def children(item: int) -> Iterable[int]:
        return Finalized((item + 1, item + 2)) if item < 12 else ()

    walk = preorder(children, 0)

    assert list(bounded(walk)) == list(expected(lambda item: (item + 1, item + 2) if item < 12 else (), 0))
    assert set(finalized) == set(range(1, 13))
    assert set(refused) == {(ValueError, "preorder already executing")}


def test_a_finalizer_that_runs_after_an_error_keeps_the_error() -> None:
    finalized: list[int] = []

    class Finalized(list[int]):
        def __del__(self) -> None:
            finalized.append(len(self))
            outcome(lambda: {}["another error"])

    def children(item: int) -> Iterable[int]:
        if item == 5:
            raise KeyError("at five")

        return Finalized((item + 1,))

    walk = preorder(children, 0)

    with pytest.raises(KeyError, match="at five"):
        list(bounded(walk))

    assert finalized == [1] * 5


def test_the_caller_may_drop_the_walk_in_the_middle() -> None:
    clutter: list[object] = []

    class Dropping(Node):
        def __del__(self) -> None:
            clutter.append(self.name)

    def children(item: Node) -> Iterable[Node]:
        advance.__setstate__((next, (iter(()),), {}, {}))  # type: ignore[attr-defined]
        gc.collect()
        clutter.extend(preorder(tuple, ()) for _ in range(1_000))

        return (Dropping("first"), Dropping("second"))

    advance = partial(next, preorder(children, Dropping("root")))

    assert advance().name == "root"

    clutter.clear()

    assert advance().name == "first"

    assert {"root", "first", "second"} <= {each for each in clutter if type(each) is str}


@pytest.mark.parametrize("container", [tuple, list, iter, lambda items: (item for item in items)])
@pytest.mark.parametrize("steps", [*range(9), 100])
def test_items_live_as_long_as_in_the_generator(
    steps: int, container: Callable[[tuple[Any, ...]], Iterable[Any]]
) -> None:
    def history(make: Callable[[Callable[[Any], Iterable[Any]], Any], Iterator[Any]]) -> list[tuple[int, set[int]]]:
        finalized_after_each_visit: list[tuple[int, set[int]]] = [(-1, set())]

        class Finalized:
            def __init__(self, number: int) -> None:
                self.number = number

            def __del__(self) -> None:
                finalized_after_each_visit[-1][1].add(self.number)

        def children(item: Finalized) -> Iterable[Finalized]:
            return container(
                tuple(Finalized(item.number * 2 + child) for child in (1, 2)) if item.number < 3 else ()
            )

        walk = make(children, Finalized(0))

        for _ in range(steps):
            finalized_after_each_visit.append((getattr(next(walk, None), "number", -1), set()))

        finalized_after_each_visit.append((-1, set()))
        del walk

        return finalized_after_each_visit

    assert history(preorder) == history(expected)


@pytest.mark.parametrize("read", [getter(Node, Node.children), lambda node: node.children], ids=["getter", "function"])
def test_a_parent_lives_until_its_children_are_walked(read: Callable[[Node], Iterable[Node]]) -> None:
    def tree() -> Node:
        root = Node("root", (Node(None), Node(None)))

        for child in root.children:
            set_field(child, "name", weakref.ref(root))

        return root

    walk = preorder(read, tree())

    assert next(walk).name == "root"
    assert [child.name().name for child in bounded(walk)] == ["root", "root"]


def test_the_walk_drops_its_levels_from_the_innermost_outward() -> None:
    closed: list[int] = []

    def children(item: int) -> Iterator[int]:
        try:
            yield item + 1
            yield item + 1
        finally:
            closed.append(item)

    def closed_by(make: Callable[[Callable[[int], Iterator[int]], int], Iterator[int]]) -> list[int]:
        closed.clear()
        walk = make(children, 0)
        deque(islice(walk, 20), maxlen=0)
        del walk
        gc.collect()

        return list(closed)

    assert closed_by(preorder) == closed_by(expected) == list(range(18, -1, -1))


CYCLES: dict[str, tuple[int, Callable[[Node, object], object]]] = {
    "the root": (0, lambda child, walk: (child, walk)),
    "the latest item": (1, lambda child, walk: (child, walk)),
    "a tuple": (2, lambda child, walk: (child, walk)),
    "a list": (2, lambda child, walk: [child, walk]),
    "an iterator": (2, lambda child, walk: iter((child, walk))),
}


@pytest.mark.parametrize(("steps", "hold"), CYCLES.values(), ids=CYCLES.keys())
def test_a_cycle_through_an_unfinished_walk_is_collected(steps: int, hold: Callable[[Node, object], object]) -> None:
    class Kept(Node):
        pass

    root = Kept("root")
    walk = preorder(getter(Node, Node.children), root)
    set_field(root, "children", hold(Kept("child"), walk))

    for _ in range(steps):
        next(walk)

    assert sum(type(each) is Kept for each in gc.get_objects()) == 2

    del root, walk
    gc.collect()

    assert sum(type(each) is Kept for each in gc.get_objects()) == 0


def test_a_cycle_through_the_function_of_a_walk_is_collected() -> None:
    class Children:
        walk: object = None

        def __call__(self, item: int) -> tuple[int, ...]:
            return (item,)

    children = Children()
    children.walk = preorder(children, 0)
    del children
    gc.collect()

    assert not any(type(each) is Children for each in gc.get_objects())


@pytest.mark.parametrize("steps", range(5))
def test_a_finalizer_may_advance_a_walk_that_is_collected(steps: int) -> None:
    advanced: list[bool] = []

    def leave_a_cycle() -> None:
        class Finalized:
            def __del__(self) -> None:
                advanced.append(type(outcome(lambda: next(walk))) is Finalized)

        children = [(Finalized(), Finalized())]
        walk = preorder(lambda _: children.pop() if children else (), Finalized())

        for _ in range(steps):
            next(walk, None)

    leave_a_cycle()
    gc.collect()

    assert len(advanced) == 3


def test_a_finished_walk_holds_nothing() -> None:
    root = Node("root", (Node("child"),))
    watched = weakref.ref(root)
    walk = preorder(partial(lambda held, node: node.children, root), root)

    assert len(list(bounded(walk))) == 2

    del root
    gc.collect()

    assert watched() is None
    assert list(islice(walk, 1)) == []


@pytest.mark.skipif(
    bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
    reason="getrefcount is not a reliable probe without the GIL",
)
@pytest.mark.parametrize("found", ITERABLES.values(), ids=ITERABLES.keys())
@pytest.mark.parametrize("read", [getter(Node, Node.children), lambda node: node.children], ids=["getter", "function"])
def test_preorder_releases_what_it_took(
    found: Callable[[], object], read: Callable[[Node], Iterable[Node]]
) -> None:
    leaves = tuple(Node("leaf") for _ in range(40))
    deep = Node("deep", leaves)

    for _ in range(20):
        deep = Node("deep", [deep, *leaves])

    watched = (deep, *leaves, deep.children, read)

    def rounds() -> None:
        for _ in range(100):
            assert len(list(bounded(preorder(read, deep)))) == 861
            deque(islice(preorder(read, deep), 30), maxlen=0)
            walked(preorder(read, Node("failing", (deep, Node("failing", found())))))  # type: ignore[arg-type]

            with pytest.raises(RuntimeError):
                list(bounded(preorder(stops, 1)))

    rounds()
    gc.collect()
    before = [sys.getrefcount(each) for each in watched]
    blocks = sys.getallocatedblocks()
    rounds()
    gc.collect()

    assert [sys.getrefcount(each) for each in watched] == before
    assert sys.getallocatedblocks() - blocks < 100
