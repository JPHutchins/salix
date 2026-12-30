import copy
import operator
import sys
import sysconfig
import threading
import time
from collections.abc import Callable, Iterable
from itertools import islice

import pytest
from pairs import NAMED_WITH_USER_CODE, NAMED_WITHOUT_USER_CODE, LyingItems
from platforms import printed_by_a_fresh_interpreter, starts_a_subprocess

from salix import (
    Struct,
    count_by,
    fields,
    flat_tuple,
    from_mapping,
    getter,
    group_by,
    preorder,
    reachable,
    replace,
    set_field,
    to_dict,
)

pytestmark = pytest.mark.skipif(
    not sysconfig.get_config_var("Py_GIL_DISABLED"), reason="not a free-threaded build"
)

THREADS = 8
ITERATIONS = 20_000
SECONDS_FOR_ONE_WRITE = 10
SECONDS_OF_COMPARING = 3
SECONDS_FOR_ONE_WALK = 60


class Point(Struct):
    x: int
    y: int = 7


def test_importing_does_not_re_enable_the_gil():
    assert not sys._is_gil_enabled()


def run_on_every_thread(work):
    failures: list[BaseException] = []

    def guarded():
        try:
            work()
        except BaseException as failure:  # noqa: BLE001
            failures.append(failure)

    threads = [threading.Thread(target=guarded) for _ in range(THREADS)]

    for thread in threads:
        thread.start()

    for thread in threads:
        thread.join()

    assert not failures, failures[:3]


def run_in_roles(work_pairs):
    roles = iter((work_pairs * THREADS)[:THREADS])
    claim = threading.Lock()

    def work():
        with claim:
            role = next(roles)

        role()

    run_on_every_thread(work)


def test_concurrent_construction_and_reads():
    def work():
        for i in range(ITERATIONS):
            point = Point(i)

            assert point.x == i
            assert point.y == 7
            assert point == Point(i, 7)
            assert hash(point) == hash((i, 7))
            assert repr(point) == f"Point(x={i}, y=7)"

    run_on_every_thread(work)


def test_concurrent_subclass_creation():
    def work():
        for i in range(ITERATIONS // 100):
            subclass = type(Point)("Sub", (Point,), {"__annotations__": {"z": int}, "z": i})

            assert subclass(1).z == i
            assert subclass.__match_args__ == ("x", "y", "z")

    run_on_every_thread(work)


def first_reads_of_fields(fresh: type) -> list[tuple[object, ...]]:
    barrier = threading.Barrier(THREADS)
    seen: list[tuple[object, ...]] = []

    def work():
        barrier.wait()
        seen.append(fields(fresh))

    run_on_every_thread(work)

    return seen


def test_concurrent_first_reads_of_fields_hand_out_one_tuple():
    for i in range(ITERATIONS // 100):
        seen = first_reads_of_fields(
            type(Point)("Fresh", (Point,), {"__annotations__": {"z": int}, "z": i})
        )

        assert len(seen) == THREADS
        assert all(records is seen[0] for records in seen)


def test_concurrent_writes_to_a_shared_mutable_struct():
    """Writes go through CPython's own member descriptor, so whatever a
    free-threaded build guarantees for __slots__ is inherited rather than
    reimplemented. This is the check on that claim."""

    class Counter(Struct, frozen=False):
        value: object

    shared = Counter(0)

    def work():
        for i in range(ITERATIONS):
            shared.value = i
            assert isinstance(shared.value, int)

    run_on_every_thread(work)


def test_concurrent_set_field_on_a_shared_frozen_struct():
    """The write path the descriptor test above does not cover, and the one that
    used to take the interpreter with it: eight threads writing one slot with a
    plain load-store-decref release the same previous value twice.

    The initial value is one element and every written one is two, so a
    set_field that quietly stopped writing would fail the assertion rather than
    pass on the value it started with.
    """

    class Holder(Struct):
        value: object

    shared = Holder([0])

    def work():
        for i in range(ITERATIONS):
            set_field(shared, "value", [i, i])

            assert len(shared.value) == 2

    run_on_every_thread(work)


def test_a_shared_struct_is_safe_to_read_from_every_thread():
    shared = Point(1, 2)

    def work():
        for _ in range(ITERATIONS):
            assert shared.x == 1
            assert shared._struct_fields_ == ("x", "y")

    run_on_every_thread(work)


def test_a_shared_struct_is_safe_to_read_while_another_thread_writes_it():
    """The read side of the write tests above, and the one that segfaulted.

    Every reader loaded a slot and then increffed what it found, which is two
    steps with a window between them; a concurrent write freed the pointer
    inside it. Measured before the fix, four writers and three readers of one
    kind: `repr` exited 134/139/134 and `==` 139/134/134, while the same loop
    reading through CPython's own member descriptor survived every time.

    Survival is the assertion, because a segfault takes pytest with it. The
    value assertions are there so that a reader which quietly stopped reading
    would fail rather than pass.
    """

    class Shared(Struct, frozen=False):
        value: object

    class Sealed(Struct):
        value: object

    shared = Shared([0, 0])
    sealed = Sealed((0, 0))

    other = Shared(object())

    rounds = ITERATIONS * 5

    def write():
        for i in range(rounds):
            shared.value = [i, i]
            set_field(sealed, "value", (i, i))

    def read():
        for i in range(rounds):
            rendered = repr(shared)
            equal = shared == other
            hashed = hash(sealed)

            if i % 1000 == 0:
                assert rendered.startswith(f"{Shared.__qualname__}(value=")
                assert equal is False
                assert isinstance(hashed, int)

    run_in_roles((write, read))


@pytest.mark.parametrize("width", [2, 40], ids=["narrow", "wide"])
def test_a_field_is_hashed_with_the_struct_unlocked(width):
    hashing = threading.Event()
    written = []
    seen_while_hashing = []

    class WaitsForAWrite:
        def __hash__(self) -> int:
            hashing.set()
            deadline = time.monotonic() + SECONDS_FOR_ONE_WRITE

            while not written and time.monotonic() < deadline:
                pass

            seen_while_hashing.extend(written)

            return 0

    instance = type(Struct)(
        "Shared", (Struct,), {"__annotations__": {f"field_{i}": object for i in range(width)}}
    )(WaitsForAWrite(), *range(1, width))

    def write():
        hashing.wait(SECONDS_FOR_ONE_WRITE)
        set_field(instance, "field_1", 0)
        written.append("written")

    writer = threading.Thread(target=write)
    writer.start()
    hash(instance)
    writer.join()

    assert seen_while_hashing == ["written"]


def test_a_shared_ordered_struct_is_safe_to_compare_while_another_thread_writes_it():
    """The fourth reader. ordering_result takes its pair of slots the way
    values_equal does, and nothing else here reaches it.

    It is the weaker of the four, and honestly so: reverting just this loop to
    a borrowed read survives 3/3 here, and 3/3 again at five times these rounds.
    The same was true of hash before the fix -- it read exactly as == did and
    exited 0/0/0 while == exited 139/134/134. One racing load per call, behind
    the richcompare dispatch, is apparently not often enough. So this pins that ordering keeps working under concurrent
    writes rather than that it would crash without the lock; the crash is pinned
    by the test above, through the helper both paths share.

    `ordered is True` is constant by design and cannot fail in the race
    direction: floor is below every tuple the writer stores, so a reader that
    returns a stale but still-above-floor value answers True exactly as a live
    one does. What it does catch is a read path that raises, or that returns
    anything other than True. Making the writer straddle floor would not buy the
    stale case either -- the reader then cannot know which value is current, so
    it could assert nothing about the result at all.
    """

    class Ranked(Struct, frozen=False, order=True):
        value: object

    shared = Ranked((0, 0))

    floor = Ranked((-1, -1))
    rounds = ITERATIONS * 5

    def write():
        for i in range(rounds):
            shared.value = (i, i)

    def read():
        for i in range(rounds):
            ordered = floor < shared

            if i % 1000 == 0:
                assert ordered is True

    run_in_roles((write, read))


@pytest.mark.parametrize("compare", [operator.eq, operator.le], ids=["equality", "ordering"])
def test_two_values_that_are_never_equal_stay_so_while_another_thread_replaces_both(
    compare: Callable[[object, object], bool],
) -> None:
    class Shared(Struct, frozen=False, order=True):
        value: float

    mine, theirs = Shared(float("nan")), Shared(float("nan"))
    readers_left = [THREADS - 1]
    claim = threading.Lock()

    def write() -> None:
        while readers_left[0] > 0:
            mine.value = float("nan")
            theirs.value = float("nan")

    def read() -> None:
        deadline = time.monotonic() + SECONDS_OF_COMPARING

        try:
            while time.monotonic() < deadline:
                assert not any(compare(mine, theirs) for _ in range(ITERATIONS))
        finally:
            with claim:
                readers_left[0] -= 1

    run_in_roles((write,) + (read,) * (THREADS - 1))


def test_a_shared_struct_is_safe_to_copy_while_another_thread_writes_it():
    """The copy path reads every slot through the same section the readers
    above use, so the load-incref window the writers exposed is closed the
    same way. Survival is the assertion. One writer, because `first >=
    second` also pins the copy being a single-section snapshot: the writer
    writes first and then second, so the source's own states always satisfy
    it, while a per-slot read could assemble (i, i+1) across a writer
    round, which the source never held."""

    class Shared(Struct, frozen=False):
        first: object
        second: object

    shared = Shared(0, 0)

    rounds = ITERATIONS * 5

    def write():
        for i in range(rounds):
            shared.first = i
            shared.second = i

    def read():
        for i in range(rounds):
            copied = copy.copy(shared)

            if i % 1000 == 0:
                assert copied.first >= copied.second

    run_in_roles((write,) + (read,) * (THREADS - 1))


def test_a_shared_struct_is_safe_to_deepcopy_while_another_thread_writes_it():
    """The deepcopy path reads the slots through the same single-section
    snapshot the copy path uses, and the ints it deep-copies are atomic, so
    `first >= second` pins the snapshot the same way. Survival is the
    assertion."""

    class Shared(Struct, frozen=False):
        first: object
        second: object

    shared = Shared(0, 0)

    rounds = ITERATIONS * 5

    def write():
        for i in range(rounds):
            shared.first = i
            shared.second = i

    def read():
        for i in range(rounds):
            copied = copy.deepcopy(shared)

            if i % 1000 == 0:
                assert copied.first >= copied.second

    run_in_roles((write,) + (read,) * (THREADS - 1))


def test_a_dict_bearing_struct_is_safe_to_deepcopy_while_another_thread_writes_its_dict():
    """The dict-branch deepcopy: the slot and the dict pointer are read
    under one section, then the dict is snapshotted by PyDict_Copy (which
    runs in C under the dict's own lock) and the snapshot is deep-copied
    outside it. The writer inserts a fresh key and pops the key from 128
    rounds earlier every round -- both change the dict's size, which raises
    mid-iteration on a build that deep-copied the live dict -- and writes
    the slot; the snapshot settles both races. Survival is the assertion;
    every written value is an int, so a copy of garbage cannot pass by
    accident."""

    class Dicted:
        pass

    class Shared(Struct, Dicted, frozen=False):
        value: object

    shared = Shared(0)
    shared.__dict__["extra"] = -1

    rounds = ITERATIONS * 5

    def write():
        for i in range(rounds):
            shared.value = i
            shared.__dict__["extra"] = i
            shared.__dict__[i % 65536] = i
            shared.__dict__.pop((i - 128) % 65536, None)

    def read():
        for i in range(rounds):
            copied = copy.deepcopy(shared)

            if i % 1000 == 0:
                assert isinstance(copied.value, int)
                assert all(isinstance(value, int) for value in copied.__dict__.values())
                assert copied.__dict__ is not shared.__dict__

    run_in_roles((write, read))


def test_a_dict_bearing_struct_is_safe_to_copy_while_another_thread_writes_its_dict():
    """The dict-copy branch: the slot and the dict pointer are read under
    one section, then the dict is copied outside it. The writer mutates the
    dict in place and writes the slot, so the race is the copy against both,
    which the dict's own lock and the section settle. Survival is the
    assertion; every written value is an int, so a copy of garbage cannot
    pass by accident."""

    class Dicted:
        pass

    class Shared(Struct, Dicted, frozen=False):
        value: object

    shared = Shared(0)
    shared.__dict__["extra"] = -1

    rounds = ITERATIONS * 5

    def write():
        for i in range(rounds):
            shared.value = i
            shared.__dict__["extra"] = i

    def read():
        for i in range(rounds):
            copied = copy.copy(shared)

            if i % 1000 == 0:
                assert isinstance(copied.value, int)
                assert isinstance(copied.__dict__["extra"], int)
                assert copied.__dict__ is not shared.__dict__

    run_in_roles((write, read))


def test_a_shared_struct_is_safe_to_replace_while_another_thread_writes_it():
    """The replace path reads the kept slots through the same single section
    the copy path uses; the changed slot is the caller's own value and takes
    no source read. One writer, because `first >= second` also pins the kept
    pair being a one-section snapshot: the writer writes first and then
    second, so the source's own states always satisfy it, while a per-slot
    read could assemble (i, i+1) across a writer round, which the source
    never held. Survival is the assertion."""

    class Shared(Struct, frozen=False):
        first: object
        second: object
        third: object

    shared = Shared(0, 0, 0)

    rounds = ITERATIONS * 5

    def write():
        for i in range(rounds):
            shared.first = i
            shared.second = i

    def read():
        for i in range(rounds):
            replaced = replace(shared, third=i)

            if i % 1000 == 0:
                assert replaced.first >= replaced.second

    run_in_roles((write,) + (read,) * (THREADS - 1))


def test_a_shared_struct_is_safe_to_replace_through_a_body_init_while_another_thread_writes_it():
    """The slow path gathers the kept fields under one section before the
    constructor call, the same guarantee the fast path gets from the copy
    primitive: one writer, and `first >= second` pins the snapshot the way
    the copy test above does. Survival is the assertion."""

    class Shared(Struct, frozen=False):
        first: object
        second: object
        third: object

        def __init__(self, first: object, second: object, third: object) -> None:
            self.first = first
            self.second = second
            self.third = third

    shared = Shared(0, 0, 0)

    rounds = ITERATIONS * 5

    def write():
        for i in range(rounds):
            shared.first = i
            shared.second = i

    def read():
        for i in range(rounds):
            replaced = replace(shared, third=i)

            if i % 1000 == 0:
                assert replaced.first >= replaced.second

    run_in_roles((write,) + (read,) * (THREADS - 1))


def test_a_shared_struct_is_safe_to_read_as_a_dict_while_another_thread_writes_it():
    """to_dict snapshots every slot under one section before it builds the
    dict. One writer, because `first >= second` pins that snapshot: the
    writer writes first and then second, so the source's own states always
    satisfy it, while a per-slot read could assemble (i, i+1) across a
    writer round, which the source never held."""

    class Shared(Struct, frozen=False):
        first: object
        second: object

    shared = Shared(0, 0)

    rounds = ITERATIONS * 5

    def write():
        for i in range(rounds):
            shared.first = i
            shared.second = i

    def read():
        for i in range(rounds):
            values = to_dict(shared)

            if i % 1000 == 0:
                assert values["first"] >= values["second"]

    run_in_roles((write,) + (read,) * (THREADS - 1))


def test_a_getter_is_safe_to_call_while_another_thread_writes_the_field():
    class Shared(Struct, frozen=False):
        value: object

    class Sealed(Struct):
        value: object

    shared = Shared([0, 0])
    sealed = Sealed([0, 0])
    read_shared = getter(Shared, Shared.value)
    read_sealed = getter(Sealed, Sealed.value)
    rounds = ITERATIONS * 5

    def write():
        for i in range(rounds):
            shared.value = [i, i]
            set_field(sealed, "value", [i, i])

    def read():
        for _ in range(rounds):
            for first, second in (read_shared(shared), read_sealed(sealed)):
                assert first == second

    run_in_roles((write, read))


def test_flat_tuple_is_safe_while_another_thread_writes_the_fields_and_the_items():
    class Shared(Struct, frozen=False):
        value: object

    shared = [Shared([0, 0]) for _ in range(5)]
    read_value = getter(Shared, Shared.value)

    def write():
        for i in range(ITERATIONS):
            shared[i % 5].value = [i, i]
            shared[i % 5] = Shared((i, i))

    def read():
        for _ in range(ITERATIONS):
            joined = flat_tuple(read_value, shared)

            assert joined[::2] == joined[1::2]
            assert len(joined) == 10

    run_in_roles((write, read))


def test_flat_tuple_is_safe_while_another_thread_changes_a_piece():
    piece = []

    def write():
        for i in range(ITERATIONS):
            piece.append([i])
            piece.append([i])
            piece.clear()

    def read():
        for _ in range(ITERATIONS):
            assert all(type(value) is list for value in flat_tuple(lambda _: piece, range(3)))

    run_in_roles((write, read))


def test_reachable_is_safe_while_another_thread_writes_the_fields():
    class Shared(Struct, frozen=False, eq=False):
        successors: object = ()

    first, second, third = shared = (Shared(), Shared(), Shared())
    read_successors = getter(Shared, Shared.successors)

    def write():
        for _ in range(ITERATIONS):
            first.successors = (Shared(), second)
            second.successors = [Shared(), third]

    def read():
        for _ in range(ITERATIONS):
            reached = reachable(read_successors, (first,))

            assert first in reached
            assert all(type(item) is Shared for item in reached)

    run_in_roles((write, read))

    assert reachable(read_successors, (first,)).issuperset(shared)


def test_reachable_is_safe_while_another_thread_changes_the_roots_and_the_successors():
    found = []

    def write():
        for i in range(ITERATIONS):
            found.append((i,))
            found.append((i,))
            found.clear()

    def read():
        for _ in range(ITERATIONS):
            assert all(type(item) is tuple for item in reachable(lambda _: found, found))

    run_in_roles((write, read))


def test_group_by_is_safe_while_another_thread_writes_the_fields() -> None:
    class Shared(Struct, frozen=False, eq=False):
        key: object = None

    items = tuple(Shared() for _ in range(3))
    read_key = getter(Shared, Shared.key)

    def write() -> None:
        for i in range(ITERATIONS):
            for item in items:
                item.key = (i % 3, object)

    def read() -> None:
        for _ in range(ITERATIONS):
            grouped = group_by(read_key, items)

            assert all(key is None or key[1] is object for key in grouped)
            assert sorted(map(id, (item for group in grouped.values() for item in group))) == sorted(map(id, items))

    run_in_roles((write, read))


def test_group_by_is_safe_while_another_thread_changes_the_items() -> None:
    items: list[tuple[int]] = []

    def write() -> None:
        for i in range(ITERATIONS):
            items.append((i % 3,))
            items.append((i % 3,))
            items.clear()

    def read() -> None:
        for _ in range(ITERATIONS):
            for key, group in group_by(lambda item: item[0], items).items():
                assert all(item == (key,) for item in group)

    run_in_roles((write, read))


def test_count_by_is_safe_while_another_thread_writes_the_fields() -> None:
    class Shared(Struct, frozen=False, eq=False):
        key: object = None

    items = tuple(Shared() for _ in range(6))
    read_key = getter(Shared, Shared.key)

    def write() -> None:
        for i in range(ITERATIONS):
            for item in items:
                item.key = (i % 3, object)

    def read() -> None:
        for _ in range(ITERATIONS):
            counted = count_by(read_key, items)

            assert all(key is None or key[1] is object for key in counted)
            assert sum(counted.values()) == len(items)

    run_in_roles((write, read))


def test_preorder_is_safe_while_another_thread_writes_the_fields() -> None:
    class Shared(Struct, frozen=False, eq=False):
        children: object = ()

    root, middle = Shared(), Shared()
    read_children = getter(Shared, Shared.children)

    def write() -> None:
        for _ in range(ITERATIONS):
            root.children = (Shared(), middle)
            middle.children = [Shared(), Shared()]
            root.children = [middle]

    def read() -> None:
        for _ in range(ITERATIONS):
            assert all(type(item) is Shared for item in islice(preorder(read_children, root), 1_000))

    run_in_roles((write, read))


def test_preorder_is_safe_while_another_thread_changes_the_children() -> None:
    children: list[tuple[int]] = []

    def write() -> None:
        for i in range(ITERATIONS):
            children.append((i,))
            children.append((i,))
            children.clear()

    def read() -> None:
        for _ in range(ITERATIONS):
            assert all(type(item) is tuple for item in islice(preorder(lambda item: () if item else children, ()), 1_000))

    run_in_roles((write, read))


@pytest.mark.parametrize("container", [tuple, list, iter])
def test_threads_that_share_a_walk_get_every_item_once(container: Callable[[range], Iterable[int]]) -> None:
    def children(item: int) -> Iterable[int]:
        return container(range(item * 8 + 1, item * 8 + 9)) if item < 585 else ()

    def found_by_every_thread() -> list[int]:
        walk = preorder(children, 0)
        found: list[int] = []
        deadline = time.monotonic() + SECONDS_FOR_ONE_WALK

        def take() -> None:
            while len(found) <= 4_681:
                try:
                    found.append(next(walk))
                except ValueError as refusal:
                    assert str(refusal) == "preorder already executing"
                    assert time.monotonic() < deadline, f"the walk took more than {SECONDS_FOR_ONE_WALK} seconds"
                except StopIteration:
                    return

        run_on_every_thread(take)

        return found

    for _ in range(20):
        assert sorted(found_by_every_thread()) == list(range(4_681))


CLASSES_CREATED = 2_000

STILL_BEING_CREATED = "until its class has finished being created"


class Forwarding(type(Struct)):
    def __new__(mcs, name, bases, namespace, **keywords):
        return super().__new__(mcs, name, bases, namespace, **keywords)


@pytest.mark.parametrize(
    ("metaclass", "class_keywords"),
    [(type(Struct), {}), (Forwarding, {"order": True})],
    ids=["direct", "through-a-metaclass-new"],
)
def test_a_class_is_unusable_from_another_thread_until_it_has_finished_being_created(metaclass, class_keywords):
    published: list[tuple[type, Struct]] = []
    writers_left = [THREADS // 2]
    writers_done = threading.Event()
    claim = threading.Lock()

    class Publishing(Struct, metaclass=metaclass, frozen=False):
        def __init_subclass__(cls, **keywords: object) -> None:
            super().__init_subclass__(**keywords)
            escaped = cls.__new__(cls)
            escaped.__setstate__((None, {"count": 5}))
            published.append((cls, escaped))

    def complete_or_refused(read, expected):
        try:
            assert read() == expected
        except (TypeError, AttributeError) as error:
            assert STILL_BEING_CREATED in str(error), error

    def write():
        try:
            for _ in range(CLASSES_CREATED):
                type(Struct)("Fielded", (Publishing,), {"__annotations__": {"count": int}, "count": 1}, **class_keywords)
        finally:
            with claim:
                writers_left[0] -= 1

                if writers_left[0] == 0:
                    writers_done.set()

    def read():
        while not writers_done.is_set():
            if not published:
                continue

            cls, escaped = published[-1]
            complete_or_refused(lambda cls=cls: tuple(field.name for field in fields(cls)), ("count",))
            complete_or_refused(lambda escaped=escaped: to_dict(escaped), {"count": 5})
            complete_or_refused(lambda cls=cls: cls(count=5).count, 5)
            complete_or_refused(lambda cls=cls: cls.__struct_defaults__, (1,))
            complete_or_refused(lambda cls=cls: cls._struct_metadata_, ((),))
            complete_or_refused(lambda cls=cls: cls.__struct_annotations__, (int,))

    run_in_roles((write, read))


@pytest.mark.parametrize("struct_class", NAMED_WITHOUT_USER_CODE + NAMED_WITH_USER_CODE)
def test_a_list_of_pairs_is_safe_to_read_while_another_thread_changes_it(struct_class: type[Struct]) -> None:
    pairs: list[object] = [("x", 1), ("y", 2)]

    def write() -> None:
        for _ in range(ITERATIONS):
            pairs[-1] = 5
            pairs[-1] = ("y", 2)
            pairs.append(5)
            pairs.pop()

    def read() -> None:
        for _ in range(ITERATIONS):
            try:
                assert from_mapping(struct_class, LyingItems(pairs)).x == 1  # type: ignore[attr-defined]
            except TypeError as refused:
                assert "items() must yield (str, value) pairs" in str(refused)

    run_in_roles((write,) + (read,) * (THREADS - 1))


def test_threads_can_build_an_exception_whose_new_returns_the_same_instance() -> None:
    kept: list[BaseException] = []

    class Shared(ValueError, Struct, frozen=False):
        x: object
        y: object

        def __new__(cls, *arguments: object, **keywords: object) -> BaseException:
            return kept[0] if kept else super().__new__(cls, *arguments)

    kept.append(Shared(object(), object()))

    def work() -> None:
        for _ in range(ITERATIONS):
            assert Shared(object(), object()).x is not None
            assert Shared(x=object(), y=object()).y is not None

    run_on_every_thread(work)


@pytest.mark.parametrize("first_copies", ("while the copy module changes", "before the copy module changes"))
def test_a_change_of_the_copy_module_is_seen_by_every_copy_that_starts_after_it(first_copies: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""
        import copy
        import threading
        import salix

        class Point(salix.Struct):
            x: object

        class Holder(salix.Struct):
            x: object

        def registered(value):
            return str, ("registered",)

        def deepcopy(value, memo=None):
            return "changed"

        def copies(point):
            return [point.__copy__(), point.__deepcopy__({{}}), Holder([Point]).__deepcopy__({{}}).x == "changed"]

        def read():
            point = Point(1)
            start.wait()
            while not changed.is_set():
                during.update(map(str, copies(point)))
            after.append(copies(point))

        if {first_copies == "before the copy module changes"}:
            copies(Point(1))
        start = threading.Barrier({THREADS})
        changed = threading.Event()
        during, after = set(), []
        threads = [threading.Thread(target=read) for _ in range({THREADS - 1})]
        for thread in threads:
            thread.start()
        start.wait()
        real, table = copy.deepcopy, copy.dispatch_table
        for _ in range(2000):
            copy.deepcopy = deepcopy
            copy.deepcopy = real
            copy.dispatch_table = {{**table, Point: registered}}
            copy.dispatch_table = table
        copy.deepcopy = deepcopy
        copy.dispatch_table = {{**table, Point: registered}}
        changed.set()
        for thread in threads:
            thread.join()
        print(after == [["registered", "registered", True]] * len(threads))
        print(during - {{"Point(x=1)", "Point(x='changed')", "registered", "True", "False"}})
    """).splitlines() == ["True", "set()"]


@starts_a_subprocess
@pytest.mark.skipif(sys.version_info < (3, 14), reason="CPython exports what makes an object immortal from 3.14")
def test_only_the_copy_hooks_are_immortal_and_every_salix_module_copies_with_them() -> None:
    assert printed_by_a_fresh_interpreter("""
        import gc, sys, weakref

        def immortal():
            return sorted(name for name, method in vars(Mixin).items() if callable(method) and sys._is_immortal(method))

        def copies(kind):
            point = kind([1])
            return [point.__copy__(), point.__deepcopy__({}), point.__replace__(x=[1])] == [point] * 3

        import salix

        Mixin = salix.Struct.__mro__[1]
        first_module = weakref.ref(sys.modules['salix'])
        print(immortal())

        class First(salix.Struct):
            x: list

        for name in [name for name in sys.modules if name == 'salix' or name.startswith('salix.')]:
            del sys.modules[name]
        import salix

        class Second(salix.Struct):
            x: list

        print(copies(First), copies(Second), salix.Struct.__mro__[1] is Mixin)
        del First
        gc.collect()
        gc.collect()
        print(first_module() is None, copies(Second), immortal())
    """).splitlines() == [
        "['__copy__', '__deepcopy__', '__replace__']",
        "True True True",
        "True True ['__copy__', '__deepcopy__', '__replace__']",
    ]
