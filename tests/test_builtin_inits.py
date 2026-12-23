import ast
import copy
import gc
import io
import types
from collections import OrderedDict, defaultdict, deque
from collections.abc import Callable
from typing import ClassVar

import pytest

from salix import Struct, replace, set_field

ARGUMENTS: dict[type, tuple[object, ...]] = {
    dict: ({"k": 1},),
    list: ([1],),
    set: ([1],),
    bytearray: (b"a",),
    deque: ([1],),
    OrderedDict: ([("k", 1)],),
    defaultdict: (int, {"k": 1}),
}

NAMES: dict[type, str] = {
    dict: "dict",
    list: "list",
    set: "set",
    bytearray: "bytearray",
    deque: "collections.deque",
    OrderedDict: "collections.OrderedDict",
    defaultdict: "collections.defaultdict",
}

BOTH_ORDERS = pytest.mark.parametrize("struct_first", [False, True], ids=["struct last", "struct first"])
EACH_BUILT_IN = pytest.mark.parametrize("built_in", ARGUMENTS)


def ordered(built_in: type, struct_first: bool) -> tuple[type, type]:
    return (Struct, built_in) if struct_first else (built_in, Struct)


def refusal_naming(name: str) -> str:
    return (
        f"a struct with fields cannot extend {name} without an __init__ of its own: "
        f"{name} takes the constructor's arguments and the fields never receive them; "
        "define __init__ and set the fields with set_field"
    )


@BOTH_ORDERS
@EACH_BUILT_IN
def test_a_field_on_a_built_in_type_is_refused(built_in: type, struct_first: bool) -> None:
    with pytest.raises(TypeError) as required:

        class Required(*ordered(built_in, struct_first)):
            x: int

    with pytest.raises(TypeError) as defaulted:

        class Defaulted(*ordered(built_in, struct_first), frozen=False):
            x: int = 0

    assert [str(required.value), str(defaulted.value)] == [refusal_naming(NAMES[built_in])] * 2


@BOTH_ORDERS
@EACH_BUILT_IN
def test_a_struct_without_fields_is_filled_by_the_built_in_type(built_in: type, struct_first: bool) -> None:
    class Fieldless(*ordered(built_in, struct_first)):
        pass

    assert built_in.__eq__(Fieldless(*ARGUMENTS[built_in]), built_in(*ARGUMENTS[built_in])) is True


@BOTH_ORDERS
@EACH_BUILT_IN
def test_an_init_of_its_own_fills_the_field_and_the_built_in_type(built_in: type, struct_first: bool) -> None:
    class OwnInit(*ordered(built_in, struct_first)):
        x: int

        def __init__(self, x: int) -> None:
            super().__init__(*ARGUMENTS[built_in])
            set_field(self, "x", x)

    assert OwnInit(3).x == OwnInit(x=3).x == 3
    assert built_in.__eq__(OwnInit(3), built_in(*ARGUMENTS[built_in])) is True


@BOTH_ORDERS
@EACH_BUILT_IN
def test_an_init_from_a_python_base_fills_the_field(built_in: type, struct_first: bool) -> None:
    class Between(built_in):
        def __init__(self, x: int) -> None:
            super().__init__(*ARGUMENTS[built_in])
            set_field(self, "x", x)

    class Inheriting(*ordered(Between, struct_first)):
        x: int

    assert Inheriting(3).x == Inheriting(x=3).x == 3
    assert built_in.__eq__(Inheriting(3), built_in(*ARGUMENTS[built_in])) is True


@BOTH_ORDERS
@EACH_BUILT_IN
def test_a_python_base_without_an_init_is_refused(built_in: type, struct_first: bool) -> None:
    class Between(built_in):
        pass

    with pytest.raises(TypeError) as refused:

        class Refused(*ordered(Between, struct_first)):
            x: int

    assert str(refused.value) == refusal_naming(NAMES[built_in])


@BOTH_ORDERS
@EACH_BUILT_IN
def test_the_first_field_below_a_struct_without_fields_is_refused(built_in: type, struct_first: bool) -> None:
    class Fieldless(*ordered(built_in, struct_first)):
        pass

    with pytest.raises(TypeError) as refused:

        class Refused(Fieldless):
            x: int

    class OwnInit(Fieldless):
        x: int

        def __init__(self, x: int) -> None:
            set_field(self, "x", x)

    assert str(refused.value) == refusal_naming(NAMES[built_in])
    assert OwnInit(3).x == 3


@BOTH_ORDERS
@EACH_BUILT_IN
def test_a_new_of_its_own_fills_the_field(built_in: type, struct_first: bool) -> None:
    class OwnNew(*ordered(built_in, struct_first)):
        x: int

        def __new__(cls, *args: object) -> object:
            instance = super().__new__(cls, *args)
            set_field(instance, "x", 3)

            return instance

    assert OwnNew(*ARGUMENTS[built_in]).x == 3
    assert built_in.__eq__(OwnNew(*ARGUMENTS[built_in]), built_in(*ARGUMENTS[built_in])) is True


@EACH_BUILT_IN
def test_an_init_behind_the_built_in_type_is_refused(built_in: type) -> None:
    class Behind:
        def __init__(self, x: int) -> None:
            set_field(self, "x", x)

    with pytest.raises(TypeError) as refused:

        class Refused(built_in, Behind, Struct):
            x: int

    class Ahead(Behind, built_in, Struct):
        x: int

    assert str(refused.value) == refusal_naming(NAMES[built_in])
    assert Ahead(3).x == 3


@EACH_BUILT_IN
def test_the_built_in_init_assigned_in_the_body_is_refused(built_in: type) -> None:
    with pytest.raises(TypeError) as refused:

        class Refused(built_in, Struct):
            x: int
            __init__ = built_in.__init__

    assert str(refused.value) == refusal_naming(NAMES[built_in])


@EACH_BUILT_IN
def test_restoring_the_object_init_is_refused(built_in: type) -> None:
    with pytest.raises(TypeError, match="it sets up its instances in __new__"):

        class Restored(built_in, Struct):
            x: int
            __init__ = object.__init__


@BOTH_ORDERS
@EACH_BUILT_IN
def test_a_refused_class_leaves_nothing_behind(built_in: type, struct_first: bool) -> None:
    def refuse() -> None:
        with pytest.raises(TypeError, match="a struct with fields cannot extend"):

            class LeftBehind(*ordered(built_in, struct_first)):
                x: int

    refuse()
    gc.collect()

    assert [
        subclass
        for base in (built_in, Struct)
        for subclass in type.__subclasses__(base)
        if subclass.__name__ == "LeftBehind"
    ] == []
    assert [
        found
        for found in gc.get_objects()
        if issubclass(type(found), type) and type.__getattribute__(found, "__name__") == "LeftBehind"
    ] == []


@pytest.mark.parametrize(
    ("built_in", "named"),
    [
        (ast.expr, "ast.AST"),
        (io.FileIO, "_io.FileIO"),
        (io.StringIO, "_io.StringIO"),
        (types.SimpleNamespace, "types.SimpleNamespace"),
        (property, "property"),
        (classmethod, "classmethod"),
        (staticmethod, "staticmethod"),
    ],
)
def test_any_other_type_whose_init_is_written_in_c_is_refused(built_in: type, named: str) -> None:
    with pytest.raises(TypeError) as refused:

        class Refused(built_in, Struct, frozen=False):
            name: str

    assert str(refused.value) == refusal_naming(named)


def test_an_ast_node_fills_its_field_through_an_init_that_forwards() -> None:
    class Node(ast.expr, Struct, frozen=False):
        _fields: ClassVar[tuple[str, ...]] = ("x",)
        x: int

        def __init__(self, *args: object, **keywords: object) -> None:
            super().__init__(*args, **keywords)

    assert Node(x=3).x == Node(3).x == 3
    assert [*ast.iter_fields(Node(x=3))] == [("x", 3)]


class BorrowedInit:
    __init__ = OSError.__init__


class Bare(Struct, frozen=False):
    __init__ = OSError.__init__


class BareFromABase(BorrowedInit, Struct, frozen=False):
    pass


class Filled(Struct, frozen=False):
    x: object
    y: object
    __init__ = OSError.__init__

    def __new__(cls, *args: object, **keywords: object) -> object:
        instance = super().__new__(cls)
        set_field(instance, "x", 1 << 70)
        set_field(instance, "y", [2])

        return instance


class FilledFromABase(BorrowedInit, Struct, frozen=False):
    x: object
    y: object

    def __new__(cls, *args: object, **keywords: object) -> object:
        instance = super().__new__(cls)
        set_field(instance, "x", 1 << 70)
        set_field(instance, "y", [2])

        return instance


@pytest.mark.parametrize("duplicate", [copy.copy, copy.deepcopy])
def test_a_struct_with_the_init_of_an_exception_is_copied_as_any_other(
    duplicate: Callable[[Struct], Struct],
) -> None:
    for fieldless in (Bare, BareFromABase):
        assert type(duplicate(fieldless.__new__(fieldless))) is fieldless

    for filled in (Filled, FilledFromABase):
        copied = duplicate(filled.__new__(filled))

        assert (type(copied), copied.x, copied.y) == (filled, 1 << 70, [2])


@pytest.mark.parametrize(
    ("borrowing", "message"),
    [
        (Bare, "descriptor '__init__' requires a 'OSError' object but received a 'Bare'"),
        (BareFromABase, "'BareFromABase' takes its __init__ from BorrowedInit,"),
        (Filled, "descriptor '__init__' requires a 'OSError' object but received a 'Filled'"),
        (FilledFromABase, "'FilledFromABase' takes its __init__ from BorrowedInit,"),
    ],
)
def test_a_struct_with_the_init_of_an_exception_is_not_replaced(borrowing: type[Struct], message: str) -> None:
    with pytest.raises(TypeError, match=message):
        replace(borrowing.__new__(borrowing))


def test_a_borrowed_exception_init_leaves_args_to_the_struct_s_replace() -> None:
    class Broad:
        __init__ = Exception.__init__

    class Raised(Broad, ValueError, Struct, frozen=False):
        pass

    assert replace(Raised("a", 1)).args == ()


def test_a_field_beside_a_borrowed_exception_init_is_refused() -> None:
    with pytest.raises(TypeError) as plain:

        class Plain(BorrowedInit, Struct):
            x: int

    with pytest.raises(TypeError) as raised:

        class Raised(BorrowedInit, OSError, Struct):
            x: int

    assert [str(plain.value), str(raised.value)] == [refusal_naming("OSError")] * 2
