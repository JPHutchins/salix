import ast
import builtins
import copy
import gc
import io
import ssl
import sys
import types
from collections import OrderedDict, defaultdict, deque
from collections.abc import Callable
from dataclasses import InitVar
from typing import ClassVar

import pytest
from platforms import extends_an_exception_from_an_extension_module

from salix import Struct, from_mapping, replace, set_field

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
        f"a struct with fields cannot leave its construction to {name}.__init__: "
        "it takes the constructor's arguments and the fields never receive them; "
        "define __init__ in Python and set the fields with set_field"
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


def init_var_refusal_naming(name: str) -> str:
    return (
        f"a struct with an InitVar cannot leave its construction to {name}.__init__: "
        "it takes the constructor's arguments and __post_init__ never receives them; "
        "define __init__ in Python"
    )


@BOTH_ORDERS
@EACH_BUILT_IN
def test_an_init_var_on_a_built_in_type_is_refused(built_in: type, struct_first: bool) -> None:
    class Seeded(Struct):
        seed: InitVar[int]

    with pytest.raises(TypeError) as required:

        class Required(*ordered(built_in, struct_first)):
            seed: InitVar[int]

    with pytest.raises(TypeError) as defaulted:

        class Defaulted(*ordered(built_in, struct_first)):
            seed: InitVar[int] = 0

    with pytest.raises(TypeError) as inherited:

        class Inherited(*((Seeded, built_in) if struct_first else (built_in, Seeded))):
            pass

    assert [str(refused.value) for refused in (required, defaulted, inherited)] == [
        init_var_refusal_naming(NAMES[built_in])
    ] * 3


@EACH_BUILT_IN
def test_a_field_beside_an_init_var_names_the_fields(built_in: type) -> None:
    with pytest.raises(TypeError) as refused:

        class Both(built_in, Struct):
            seed: InitVar[int]
            x: int

    assert str(refused.value) == refusal_naming(NAMES[built_in])


@EACH_BUILT_IN
def test_a_class_var_alone_leaves_the_built_in_type_to_fill_the_struct(built_in: type) -> None:
    class Limited(built_in, Struct):
        limit: ClassVar[int] = 3

    assert built_in.__eq__(Limited(*ARGUMENTS[built_in]), built_in(*ARGUMENTS[built_in])) is True


@BOTH_ORDERS
@EACH_BUILT_IN
def test_an_init_or_new_of_its_own_receives_the_init_var(built_in: type, struct_first: bool) -> None:
    received: list[object] = []

    class OwnInit(*ordered(built_in, struct_first)):
        seed: InitVar[int]

        def __init__(self, seed: int) -> None:
            received.append(seed)

    class OwnNew(*ordered(built_in, struct_first)):
        seed: InitVar[object]

        def __new__(cls, *seed: object) -> object:
            received.append(seed)

            return super().__new__(cls, *seed)

    OwnInit(3)
    OwnNew(*ARGUMENTS[built_in])

    assert received == [3, ARGUMENTS[built_in]]


def test_an_init_var_beside_a_borrowed_exception_init_is_refused() -> None:
    with pytest.raises(TypeError) as refused:

        class Borrowing(Struct):
            seed: InitVar[int]
            __init__ = OSError.__init__

    assert str(refused.value) == init_var_refusal_naming("OSError")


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
        with pytest.raises(TypeError, match="a struct with fields cannot leave its construction to"):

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


def test_a_replace_keeps_the_args_beside_a_borrowed_exception_init() -> None:
    class Broad:
        __init__ = Exception.__init__

    class Raised(Broad, ValueError, Struct, frozen=False):
        pass

    assert replace(Raised("a", 1)).args == ("a", 1)


def test_a_field_beside_a_borrowed_exception_init_is_refused() -> None:
    with pytest.raises(TypeError) as plain:

        class Plain(BorrowedInit, Struct):
            x: int

    with pytest.raises(TypeError) as raised:

        class Raised(BorrowedInit, OSError, Struct):
            x: int

    assert [str(plain.value), str(raised.value)] == [refusal_naming("OSError")] * 2


def with_the_init_in_the_body(
    exception: type[BaseException], init: object, namespace: dict[str, object]
) -> type[Struct]:
    return type(Struct)("Built", (Struct, exception), {**namespace, "__init__": init})


def with_the_init_on_an_exception_behind(
    exception: type[BaseException], init: object, namespace: dict[str, object]
) -> type[Struct]:
    return type(Struct)("Built", (Struct, type("Mine", (exception,), {"__init__": init})), namespace)


def with_the_init_on_a_struct_without_fields(
    exception: type[BaseException], init: object, namespace: dict[str, object]
) -> type[Struct]:
    return type(Struct)("Built", (with_the_init_in_the_body(exception, init, {}),), namespace)


EACH_SOURCE_OF_THE_INIT = pytest.mark.parametrize(
    "build",
    [
        with_the_init_in_the_body,
        with_the_init_on_an_exception_behind,
        with_the_init_on_a_struct_without_fields,
    ],
)


@EACH_SOURCE_OF_THE_INIT
@pytest.mark.parametrize("default", [{}, {"x": 1}], ids=["required", "defaulted"])
@pytest.mark.parametrize(
    ("exception", "init"),
    [
        (OSError, OSError.__init__),
        (OSError, BaseException.__init__),
        (ImportError, ImportError.__init__),
        (ValueError, ValueError.__init__),
        (ValueError, Exception.__init__),
        (ValueError, OSError.__init__),
        (ValueError, dict.__init__),
        *(
            [
                (builtins.ExceptionGroup, builtins.ExceptionGroup.__init__),
                (builtins.ExceptionGroup, BaseException.__init__),
            ]
            if sys.version_info >= (3, 11)
            else []
        ),
    ],
    ids=lambda value: value.__name__ if isinstance(value, type) else value.__objclass__.__name__,
)
def test_a_field_on_an_exception_with_an_assigned_built_in_init_is_refused(
    exception: type[BaseException],
    init: types.WrapperDescriptorType,
    default: dict[str, object],
    build: Callable[[type[BaseException], object, dict[str, object]], type[Struct]],
) -> None:
    with pytest.raises(TypeError) as refused:
        build(exception, init, {"__annotations__": {"x": int}, **default})

    assert str(refused.value) == refusal_naming(init.__objclass__.__name__)


@EACH_SOURCE_OF_THE_INIT
@pytest.mark.parametrize("exception", [OSError, ValueError])
def test_a_field_on_an_exception_with_an_assigned_python_init_is_left_to_it(
    exception: type[BaseException],
    build: Callable[[type[BaseException], object, dict[str, object]], type[Struct]],
) -> None:
    def init(self: Struct, x: int) -> None:
        set_field(self, "x", x + 1)

    assert build(exception, init, {"__annotations__": {"x": int}})(7).x == 8


class InitFromABase(BorrowedInit, OSError, Struct, frozen=False):
    pass


class InitInTheBody(OSError, Struct, frozen=False):
    __init__ = OSError.__init__


@pytest.mark.parametrize("duplicate", [copy.copy, copy.deepcopy, replace])
@pytest.mark.parametrize("borrowing", [InitFromABase, InitInTheBody])
def test_an_exception_with_a_borrowed_init_keeps_what_it_stores(
    borrowing: type[Struct], duplicate: Callable[[Struct], Struct]
) -> None:
    error = borrowing(2, "gone")
    error.filename = "assigned"
    duplicated = duplicate(error)

    assert duplicated is not error
    assert (duplicated.args, duplicated.errno, duplicated.strerror, duplicated.filename) == (
        (2, "gone"),
        2,
        "gone",
        "assigned",
    )


def test_an_own_new_beside_a_borrowed_init_takes_the_fields() -> None:
    class HttpError(OSError, Struct, frozen=False):
        status: int
        __init__ = OSError.__init__

        def __new__(cls, status: int) -> object:
            instance = super().__new__(cls, status, "gone")
            set_field(instance, "status", status)

            return instance

    for built in (replace(HttpError(404), status=500), from_mapping(HttpError, {"status": 500})):
        assert (built.status, built.errno, built.args) == (500, 500, (500, "gone"))


@extends_an_exception_from_an_extension_module
@pytest.mark.parametrize("duplicate", [copy.copy, copy.deepcopy])
def test_a_copy_beside_a_borrowed_init_calls_no_own_new(duplicate: Callable[[Struct], Struct]) -> None:
    class TlsError(ssl.SSLError, Struct, frozen=False):
        host: str
        __init__ = OSError.__init__

        def __new__(cls, host: str) -> object:
            instance = super().__new__(cls, 1, "handshake failed")
            set_field(instance, "host", host)

            return instance

    duplicated = duplicate(TlsError("example"))

    assert (duplicated.host, duplicated.errno, duplicated.args) == ("example", 1, (1, "handshake failed"))


def test_the_init_of_another_exception_is_not_replaced() -> None:
    class Misfitted(ValueError, Struct, frozen=False):
        __init__ = OSError.__init__

    with pytest.raises(TypeError, match="requires a 'OSError' object but received a 'Misfitted'"):
        replace(Misfitted.__new__(Misfitted))


@pytest.mark.parametrize("built_in", [ImportError, OSError])
def test_a_mapping_builds_a_fieldless_exception_with_a_borrowed_init_as_one_without(
    built_in: type[Exception],
) -> None:
    def described(namespace: dict[str, object]) -> tuple[object, ...]:
        hooked: list[object] = []
        built = type(Struct)(
            "Built",
            (built_in, Struct),
            {"__post_init__": lambda self: hooked.append(self.args), **namespace},
            frozen=False,
        )
        error = from_mapping(built, {})

        with pytest.raises(TypeError) as refused:
            from_mapping(built, {"name": "module"})

        return hooked, error.args, getattr(error, "characters_written", "unset"), str(refused.value)

    borrowed = described({"__init__": built_in.__init__})

    assert borrowed == described({})
    assert borrowed[0] == [()]
