import gc
import sys
import sysconfig
import threading
import weakref
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any

import pytest
from platforms import starts_a_thread

from salix import Getter, Struct, count_by, getter, group_by, preorder, reachable

COPIES = 32
QUERIES_BEFORE_COPIES = 16

copies_getters = pytest.mark.skipif(
    not sysconfig.get_config_var("Py_GIL_DISABLED") or sys.version_info < (3, 14),
    reason="only free-threaded builds copy a getter, and 3.13 can't defer its reference count",
)


class Observed:
    def __init__(self, observe: Callable[[], object]) -> None:
        self.observe = observe

    def __hash__(self) -> int:
        self.observe()

        return 0

    def __iter__(self) -> Iterator[Any]:
        self.observe()

        return iter(())


class Node(Struct, eq=False):
    key: Any
    children: Any = ()

    def __hash__(self) -> int:
        return hash(self.key)


class Other(Struct):
    key: Any


FUNCTIONS: tuple[tuple[Callable[..., Iterable[Any]], object], ...] = (
    (reachable, Node.children),
    (preorder, Node.children),
    (count_by, Node.key),
    (group_by, Node.key),
)
every_function = pytest.mark.parametrize(
    ("function", "field"), FUNCTIONS, ids=[function.__name__ for function, _ in FUNCTIONS]
)


def argument_of(function: Callable[..., Iterable[Any]], *nodes: Node) -> object:
    return Node("root", nodes) if function is preorder else nodes


def query_often(function: Callable[..., Iterable[Any]], read: Getter[Any, Any], times: int) -> None:
    for _ in range(times):
        list(function(read, argument_of(function)))


def in_another_thread(work: Callable[[], object]) -> object:
    with ThreadPoolExecutor(1) as threads:
        return threads.submit(work).result()


def copies_of(read: Getter[Any, Any]) -> int:
    return sum(type(found) is Getter for found in gc.get_referents(read))


@copies_getters
@every_function
def test_a_query_of_another_thread_holds_no_reference_on_the_getter(
    function: Callable[..., Iterable[Any]], field: Any
) -> None:
    read = getter(Node, field)
    seen: list[int] = []
    observed = Observed(lambda: seen.append(sys.getrefcount(read)))
    argument = argument_of(function, Node(observed, observed))

    def references_held() -> int:
        for _ in range(QUERIES_BEFORE_COPIES + 1):
            list(function(read, argument))

        seen.clear()
        observed.observe()
        list(function(read, argument))

        return max(seen[1:]) - seen[0]

    assert in_another_thread(references_held) == 0


@pytest.mark.parametrize(
    "shared",
    [
        pytest.param(False, id="one thread"),
        pytest.param(True, id="shared", marks=starts_a_thread),
    ],
)
@every_function
def test_a_partial_may_drop_the_getter_in_the_middle(
    function: Callable[..., Iterable[Any]], field: Any, shared: bool
) -> None:
    clutter: list[object] = []

    def drop() -> None:
        query.__setstate__((function, (), {}, {}))  # type: ignore[attr-defined]
        gc.collect()
        clutter.extend(getter(Other, Other.key) for _ in range(1_000))
        clutter.extend((index, index) for index in range(1_000))

    query = partial(function, getter(Node, field))
    observed = Observed(drop)

    if shared:
        in_another_thread(
            lambda: query_often(function, query.args[0], QUERIES_BEFORE_COPIES + 1)
        )

    found = list(query(argument_of(function, Node(observed, observed), Node("last"))))

    assert query.args == ()
    assert len(found) == (3 if function is preorder else 2)


@copies_getters
def test_copies_come_after_some_queries_of_other_threads() -> None:
    read = getter(Node, Node.key)
    query_often(count_by, read, 10 * QUERIES_BEFORE_COPIES)
    in_another_thread(lambda: query_often(count_by, read, QUERIES_BEFORE_COPIES))

    assert copies_of(read) == 0

    in_another_thread(lambda: query_often(count_by, read, 10))

    assert copies_of(read) == 1


def on_live_threads(count: int, work: Callable[[], Any]) -> list[Any]:
    gate = threading.Barrier(count, timeout=60)

    def together() -> Any:
        gate.wait()

        try:
            return work()
        finally:
            gate.wait()

    with ThreadPoolExecutor(count) as threads:
        return [done.result() for done in [threads.submit(together) for _ in range(count)]]


@copies_getters
def test_threads_query_with_copies_of_their_own() -> None:
    read = getter(Node, Node.children)

    def copies_used() -> set[int]:
        query_often(preorder, read, QUERIES_BEFORE_COPIES + 1)

        return {
            id(found)
            for _ in range(10)
            for found in gc.get_referents(preorder(read, Node(1)))
            if type(found) is Getter
        }

    used = on_live_threads(8, copies_used)

    assert all(len(copies) == 1 for copies in used)
    assert id(read) not in set().union(*used)
    assert len(set().union(*used)) > 4


@copies_getters
def test_more_threads_than_copies_share_a_getter() -> None:
    nodes = tuple(Node(index % 3) for index in range(9))

    for _ in range(10):
        read = getter(Node, Node.key)

        def counts_right(read: Getter[Any, Any] = read) -> bool:
            return all(
                count_by(read, nodes) == {0: 3, 1: 3, 2: 3}
                for _ in range(2 * QUERIES_BEFORE_COPIES)
            )

        for _ in range(2):
            assert all(on_live_threads(2 * COPIES, counts_right))
            assert COPIES // 2 < copies_of(read) <= COPIES


@copies_getters
def test_a_copy_neither_keeps_the_getter_nor_stays_after_it() -> None:
    class Local(Struct):
        children: tuple[Any, ...] = ()

    read = [getter(Local, Local.children)]

    def last_walk() -> Iterator[Local]:
        return [
            preorder(read[0], Local((Local(),))) for _ in range(QUERIES_BEFORE_COPIES + 1)
        ].pop()

    walked: Any = in_another_thread(last_walk)
    read.clear()
    gc.collect()

    def getters() -> int:
        return sum(type(found) is Getter for found in gc.get_referrers(Local))

    assert getters() == 1
    assert list(walked) == [Local((Local(),)), Local()]
    assert getters() == 0


@copies_getters
def test_a_class_that_holds_a_shared_getter_of_itself_is_collected() -> None:
    def make() -> weakref.ref[type]:
        class Local(Struct):
            key: int

        Local.read = getter(Local, Local.key)  # type: ignore[attr-defined]
        read: Getter[Any, Any] = Local.read  # type: ignore[attr-defined]

        def work() -> None:
            for _ in range(2 * QUERIES_BEFORE_COPIES):
                count_by(read, (Local(1),))

        in_another_thread(work)
        assert copies_of(read) == 1

        return weakref.ref(Local)

    released = make()
    gc.collect()
    gc.collect()

    assert released() is None
