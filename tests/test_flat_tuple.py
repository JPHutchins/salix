import gc
import sys
import sysconfig
from functools import partial
from operator import itemgetter

import pytest

from salix import Struct, flat_tuple, getter, set_field


class Node(Struct):
    name: str
    children: object = ()


class Other(Struct):
    children: object = ()


class Interrupted(BaseException):
    pass


class Sequence:
    def __init__(self, *values):
        self.values = values

    def __getitem__(self, index):
        return self.values[index]


class RefusesALengthHint:
    def __iter__(self):
        return iter((1, 2))

    def __length_hint__(self):
        raise RuntimeError("the length hint was asked for")


class DerivedTuple(tuple):
    __slots__ = ()

    def __iter__(self):
        return iter(("derived",))


class DerivedList(list):
    def __iter__(self):
        return iter(("derived",))


class StopsInIter:
    def __iter__(self):
        raise StopIteration("from __iter__")


class FailsInNext:
    def __init__(self, error):
        self.error = error
        self.left = 2

    def __iter__(self):
        return self

    def __next__(self):
        if self.left == 0:
            raise self.error

        self.left -= 1

        return self.left


class FailsAfresh:
    def __iter__(self):
        return yields_then_fails()


def yields_then_fails():
    yield 1
    raise KeyError("from a generator")


def expected(pieces, items):
    return tuple([value for item in items for value in pieces(item)])


def outcome(run):
    try:
        return run()
    except BaseException as error:  # noqa: BLE001
        return type(error), str(error)


PIECES = {
    "empty": lambda: (),
    "a tuple": lambda: (1, 2),
    "a list": lambda: [1, 2],
    "a string": lambda: "ab",
    "a dict": lambda: {"a": 1},
    "a generator": lambda: (value for value in (1, 2)),
    "a sequence": lambda: Sequence(1, 2),
    "a derived tuple": lambda: DerivedTuple((1, 2)),
    "a derived list": lambda: DerivedList((1, 2)),
    "nested": lambda: ((1, 2), [3]),
    "no length hint": RefusesALengthHint,
    "not iterable": lambda: 3,
    "None": lambda: None,
    "StopIteration from __iter__": StopsInIter,
    "StopIteration from __next__": lambda: FailsInNext(StopIteration("ends")),
    "an error from __next__": lambda: FailsInNext(ValueError("fails")),
    "an interrupt from __next__": lambda: FailsInNext(Interrupted("stops")),
    "an error from a generator": yields_then_fails,
}


@pytest.mark.parametrize("piece", PIECES.values(), ids=PIECES.keys())
@pytest.mark.parametrize("read", [getter(Node, Node.children), lambda node: node.children], ids=["getter", "function"])
def test_flat_tuple_equals_the_comprehension(piece, read):
    def nodes():
        return [Node("first", (0,)), Node("second", piece()), Node("last", (9,))]

    assert outcome(lambda: flat_tuple(read, nodes())) == outcome(lambda: expected(read, nodes()))


@pytest.mark.parametrize("size", [0, 1, 7, 15, 16, 17, 32, 33, 100, 5_000])
@pytest.mark.parametrize("container", [tuple, list, iter])
def test_flat_tuple_keeps_every_value_in_order_at_any_size(size, container):
    values = [object() for _ in range(size)]
    one_piece = [Node("all", container(values))]
    many_pieces = [Node("one", container([value])) for value in values]

    for nodes in (one_piece, many_pieces):
        joined = flat_tuple(getter(Node, Node.children), nodes)

        assert type(joined) is tuple
        assert len(joined) == size
        assert all(left is right for left, right in zip(joined, values, strict=True))


@pytest.mark.parametrize(
    ("pieces", "items"),
    [
        (tuple, ()),
        (tuple, iter(())),
        (3, ()),
        (3, (1,)),
        (tuple, 3),
        (3, 3),
        (tuple, StopsInIter()),
        (str.split, ("a b", "c")),
        (getter(Node, Node.children), (Node("a", (1,)), Other((2,)))),
        (getter(Node, Node.children), (Node("a", (1,)), 3)),
        (getter(Node, Node.children), (Node("a", (1,)), Node.__new__(Node))),
    ],
)
def test_flat_tuple_equals_the_comprehension_for_any_function_and_items(pieces, items):
    assert outcome(lambda: flat_tuple(pieces, items)) == outcome(lambda: expected(pieces, items))


def test_a_stop_iteration_from_the_function_gets_out():
    def stops_at_two(value):
        if value == 2:
            raise StopIteration("at two")

        return (value,)

    with pytest.raises(StopIteration, match="at two"):
        flat_tuple(stops_at_two, [1, 2, 3])


def test_a_stop_iteration_from_the_iter_of_a_piece_gets_out():
    with pytest.raises(StopIteration, match="from __iter__"):
        flat_tuple(lambda value: StopsInIter() if value == 2 else (value,), [1, 2, 3])


@pytest.mark.parametrize("error", [ValueError("fails"), Interrupted("stops")])
def test_an_error_from_the_items_gets_out(error):
    with pytest.raises(type(error), match=str(error)):
        flat_tuple(lambda value: (value,), FailsInNext(error))


@pytest.mark.parametrize("count", [0, 1, 3])
def test_flat_tuple_takes_two_arguments(count):
    with pytest.raises(TypeError, match=rf"flat_tuple\(\) takes exactly 2 arguments \({count} given\)"):
        flat_tuple(*(tuple, (), 3)[:count])


def test_flat_tuple_takes_no_keyword_arguments():
    with pytest.raises(TypeError, match="takes no keyword arguments"):
        flat_tuple(tuple, items=())


def test_flat_tuple_may_be_called_from_the_function_it_calls():
    def flattened(node):
        return (node.name, *flat_tuple(flattened, node.children))

    tree = Node("a", (Node("b", (Node("c"),)), Node("d")))

    assert flattened(tree) == ("a", "b", "c", "d")


def test_the_function_may_drop_every_item():
    nodes = [Node(str(index), [object(), object()]) for index in range(100)]

    def drops_the_items(node):
        nodes.clear()
        gc.collect()

        return node.children

    assert len(flat_tuple(drops_the_items, nodes)) == 2


def test_the_items_may_change_the_field_that_was_just_read():
    node = Node("a", [object()])

    def items():
        for index in range(100):
            yield node
            set_field(node, "children", [index, object()])

    assert flat_tuple(getter(Node, Node.children), items())[1::2] == tuple(range(99))


def test_an_item_lives_until_its_pieces_are_in_the_result():
    class Folder:
        def __init__(self, index):
            self.names = [f"file{index}"]

        def __del__(self):
            self.names.clear()

    def names(folder):
        return map(str, folder.names)

    comprehension = tuple([name for folder in map(Folder, range(2)) for name in names(folder)])

    assert flat_tuple(names, map(Folder, range(2))) == comprehension == ("file0", "file1")


@pytest.mark.parametrize("read", [getter(Node, Node.children), lambda node: node.children])
def test_a_finalizer_may_change_everything_in_the_middle(read):
    finalized = []

    class Disruptive:
        def __init__(self, target):
            self.target = target

        def __del__(self):
            finalized.append(self.target[0])
            self.target.clear()
            flat_tuple(getter(Node, Node.children), [Node("inner", list(range(50)))])
            gc.collect()

    def disruptive_nodes():
        for index in range(100):
            piece = [index, str(index)]

            yield Node(Disruptive(piece), piece)

        assert finalized

    assert flat_tuple(read, disruptive_nodes()) == tuple(
        value for index in range(100) for value in (index, str(index))
    )
    assert sorted(finalized) == list(range(100))


def test_a_finalizer_in_a_piece_may_drop_the_piece():
    class Disruptive:
        def __init__(self, item):
            self.item = item

        def __del__(self):
            self.item.clear()
            gc.collect()

    def piece_of(item):
        finalizer = Disruptive(item)
        yield len(item)
        del finalizer
        yield len(item)

    def new_item(_):
        item = []
        item.append(piece_of(item))

        return item

    assert flat_tuple(itemgetter(0), map(new_item, range(50))) == (1, 0) * 50


def test_the_caller_may_drop_the_function_in_the_middle():
    class Local(Struct):
        children: object

    def items():
        for index in range(100):
            if index == 1:
                flatten.__setstate__((flat_tuple, (), {}, {}))
                gc.collect()
                clutter.extend(getter(Node, Node.name) for _ in range(1_000))

            yield Local((index,))

    clutter = []
    flatten = partial(flat_tuple, getter(Local, Local.children))

    assert flatten(items()) == tuple(range(100))


def test_a_collection_in_the_middle_keeps_the_values():
    def pieces(index):
        gc.collect()

        return [[index]]

    assert flat_tuple(pieces, range(40)) == tuple([index] for index in range(40))


@pytest.mark.skipif(
    bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
    reason="getrefcount is not a reliable probe without the GIL",
)
@pytest.mark.parametrize("failing", [None, 3, FailsAfresh()], ids=["whole", "not iterable", "error"])
@pytest.mark.parametrize("read", [getter(Node, Node.children), lambda node: node.children], ids=["getter", "function"])
@pytest.mark.parametrize("container", [tuple, list])
def test_flat_tuple_releases_what_it_took(failing, read, container):
    value = object()
    nodes = [Node("a", container([value] * 5)) for _ in range(6)]
    last = Node("last", () if failing is None else failing)
    watched = (value, nodes, last, *nodes, nodes[0].children, last.children, read)

    def rounds():
        for _ in range(200):
            outcome(lambda: flat_tuple(read, nodes))
            outcome(lambda: flat_tuple(read, [*nodes, last]))

    rounds()
    gc.collect()
    before = [sys.getrefcount(each) for each in watched]
    blocks = sys.getallocatedblocks()
    rounds()
    gc.collect()

    assert [sys.getrefcount(each) for each in watched] == before
    assert sys.getallocatedblocks() - blocks < 100
