import builtins
import copy
import ssl
import struct
import sys
import threading
from collections.abc import Callable
from types import MemberDescriptorType

import pytest
from platforms import extends_an_exception_from_an_extension_module

from salix import Struct, replace, set_field

CONSTRUCTOR_ARGUMENTS: dict[type[BaseException], tuple[object, ...]] = {
    OSError: (2, "missing"),
    StopIteration: (404,),
    SyntaxError: ("invalid", ("file", 1, 2, "text", 3, 4)),
    SystemExit: (404,),
    UnicodeDecodeError: ("ascii", b"xyz", 0, 1, "why"),
    UnicodeEncodeError: ("ascii", "xyz", 0, 1, "why"),
    UnicodeTranslateError: ("xyz", 0, 1, "why"),
}


def constructor_arguments(exception: type[BaseException]) -> tuple[object, ...]:
    return next(
        (CONSTRUCTOR_ARGUMENTS[base] for base in exception.__mro__ if base in CONSTRUCTOR_ARGUMENTS),
        ("message",),
    )


def stored_members(exception: type[BaseException]) -> dict[str, MemberDescriptorType]:
    return {
        name: value
        for base in exception.__mro__
        if base is not BaseException
        for name, value in vars(base).items()
        if isinstance(value, MemberDescriptorType)
    }


def is_exception_group(exception: type[BaseException]) -> bool:
    return sys.version_info >= (3, 11) and issubclass(exception, builtins.BaseExceptionGroup)


STORING_EXCEPTIONS = tuple(
    value
    for value in vars(builtins).values()
    if isinstance(value, type)
    and issubclass(value, BaseException)
    and stored_members(value)
    and not is_exception_group(value)
)


@pytest.mark.parametrize("exception", STORING_EXCEPTIONS)
def test_the_members_of_a_built_in_exception_cover_its_storage(exception: type[BaseException]) -> None:
    word = struct.calcsize("P")

    assert exception.__basicsize__ == BaseException.__basicsize__ + word * (
        len(stored_members(exception)) + issubclass(exception, OSError)
    )


def without_fields(exception: type[BaseException], frozen: bool) -> BaseException:
    class Fieldless(exception, Struct, frozen=frozen):
        pass

    return Fieldless(*constructor_arguments(exception))


def with_an_own_init(exception: type[BaseException], frozen: bool) -> BaseException:
    class OwnInit(exception, Struct, frozen=frozen):
        status: int

        def __init__(self, status: int) -> None:
            super().__init__(*constructor_arguments(exception))
            set_field(self, "status", status)

    return OwnInit(404)


def with_an_own_new(exception: type[BaseException], frozen: bool) -> BaseException:
    class OwnNew(exception, Struct, frozen=frozen):
        status: int = 0

        def __new__(cls, *args: object) -> object:
            return super().__new__(cls, *args)

    return OwnNew(*constructor_arguments(exception))


def with_the_object_init(exception: type[BaseException], frozen: bool) -> BaseException:
    class ObjectInit(exception, Struct, frozen=frozen):
        status: int
        __init__ = object.__init__

    return ObjectInit(404)


every_shape = pytest.mark.parametrize(
    "build", [without_fields, with_an_own_init, with_an_own_new, with_the_object_init]
)
every_copier = pytest.mark.parametrize("copier", [copy.copy, copy.deepcopy])


def store_a_distinct_value(error: BaseException, member: MemberDescriptorType, position: int) -> object:
    marker = threading.Lock()

    try:
        member.__set__(error, marker)
    except TypeError:
        member.__set__(error, 100 + position)

        return 100 + position

    return marker


def test_every_exception_that_refuses_a_field_stores_a_member() -> None:
    assert {
        AttributeError,
        ImportError,
        NameError,
        OSError,
        StopIteration,
        SyntaxError,
        SystemExit,
        UnicodeDecodeError,
        UnicodeEncodeError,
        UnicodeTranslateError,
    } <= set(STORING_EXCEPTIONS)


@every_copier
@every_shape
@pytest.mark.parametrize("frozen", [True, False])
@pytest.mark.parametrize("exception", STORING_EXCEPTIONS)
def test_a_copy_keeps_every_member_the_exception_stores(
    exception: type[BaseException],
    frozen: bool,
    build: Callable[[type[BaseException], bool], BaseException],
    copier: Callable[[BaseException], BaseException],
) -> None:
    error = build(exception, frozen)
    stored = {
        name: store_a_distinct_value(error, member, position)
        for position, (name, member) in enumerate(stored_members(exception).items())
    }
    copied = copier(error)

    assert copied is not error
    assert {name: getattr(copied, name) for name in stored} == stored


@every_copier
@every_shape
@pytest.mark.parametrize("written", [0, 7])
def test_a_copy_keeps_the_characters_written(
    written: int,
    build: Callable[[type[BaseException], bool], BaseException],
    copier: Callable[[BaseException], BaseException],
) -> None:
    error = build(BlockingIOError, False)
    error.characters_written = written

    assert copier(error).characters_written == written


@every_copier
@pytest.mark.parametrize("build", [without_fields, with_an_own_init, with_an_own_new])
def test_a_copy_leaves_unset_characters_written_unset(
    build: Callable[[type[BaseException], bool], BaseException],
    copier: Callable[[BaseException], BaseException],
) -> None:
    error = build(BlockingIOError, False)

    assert not hasattr(error, "characters_written")
    assert not hasattr(copier(error), "characters_written")


@every_copier
@every_shape
def test_a_copy_leaves_a_deleted_member_unset(
    build: Callable[[type[BaseException], bool], BaseException],
    copier: Callable[[BaseException], BaseException],
) -> None:
    error = build(OSError, False)
    del error.errno
    copied = copier(error)

    assert copied.errno is None
    assert str(copied) == str(error)


@every_copier
def test_a_copy_leaves_the_state_of_the_raise_behind(copier: Callable[[BaseException], BaseException]) -> None:
    error = without_fields(OSError, False)

    with pytest.raises(OSError):
        try:
            raise KeyError
        except KeyError as cause:
            raise error from cause

    copied = copier(error)

    assert error.__traceback__ is not None
    assert error.__context__ is error.__cause__ is not None
    assert error.__suppress_context__ is True
    assert (copied.__traceback__, copied.__context__, copied.__cause__) == (None, None, None)
    assert copied.__suppress_context__ is False


class Missing(AttributeError, Struct, frozen=False):
    pass


def test_a_deepcopy_detaches_a_stored_value_that_is_also_in_the_args() -> None:
    value = ["code"]

    class Exiting(SystemExit, Struct, frozen=False):
        pass

    error = Exiting(value)
    copied = copy.deepcopy(error)

    assert copied.code == value
    assert copied.code is copied.args[0]
    assert copied.code is not value


def test_a_deepcopy_shares_a_stored_value_that_it_has_not_copied() -> None:
    value = ["name"]

    assert copy.deepcopy(Missing("message", name=value)).name is value


def test_a_deepcopy_of_an_object_that_holds_its_error_reaches_the_copied_object() -> None:
    class Holder:
        error: Missing

    holder = Holder()
    holder.error = Missing("message", obj=holder)
    copied = copy.deepcopy(holder)

    assert copied is not holder
    assert copied.error.obj is copied


def test_copies_release_the_values_they_stored() -> None:
    value = object()
    error = Missing("message", name=value)
    before = sys.getrefcount(value)

    for _ in range(100):
        copy.copy(error)
        copy.deepcopy(error)

    assert sys.getrefcount(value) == before


@every_copier
def test_a_copy_calls_neither_an_own_new_nor_the_metaclass(copier: Callable[[BaseException], BaseException]) -> None:
    calls: list[str] = []

    class Recording(type(Struct)):
        def __call__(cls, *args: object) -> object:
            calls.append("metaclass")

            return super().__call__(*args)

    class HttpError(OSError, Struct, metaclass=Recording):
        status: int = 0

        def __new__(cls, status: int, reason: str) -> object:
            calls.append("new")
            instance = super().__new__(cls, f"{status} {reason}")
            set_field(instance, "status", status)

            return instance

    error = HttpError(404, "gone")

    assert calls == ["metaclass", "new"]

    copied = copier(error)

    assert calls == ["metaclass", "new"]
    assert (copied.status, copied.args) == (404, error.args)


@every_copier
@pytest.mark.parametrize("exception", STORING_EXCEPTIONS)
def test_a_copy_of_no_built_in_exception_calls_an_own_new(
    exception: type[BaseException], copier: Callable[[BaseException], BaseException]
) -> None:
    calls: list[type] = []

    class Recording(exception, Struct, frozen=False):
        def __new__(cls, *args: object) -> object:
            calls.append(cls)

            return super().__new__(cls, *args)

    copier(Recording(*constructor_arguments(exception)))

    assert calls == [Recording]


@extends_an_exception_from_an_extension_module
@every_copier
def test_a_copy_refuses_an_object_of_another_class(copier: Callable[[BaseException], BaseException]) -> None:
    returned: list[BaseException] = []

    class ReturnsAnother(type(Struct)):
        def __call__(cls, *args: object) -> object:
            return returned[0] if returned else super().__call__(*args)

    class Failed(ssl.SSLError, Struct, metaclass=ReturnsAnother):
        pass

    error = Failed(1, "gone", "file")
    returned.append(ValueError("other"))

    with pytest.raises(TypeError, match=r"ValueError\.__new__\(Failed\) is not safe"):
        copier(error)


@extends_an_exception_from_an_extension_module
@every_copier
def test_a_copy_calls_the_class_of_an_exception_from_an_extension(
    copier: Callable[[BaseException], BaseException],
) -> None:
    calls: list[type] = []

    class Recording(ssl.SSLError, Struct, frozen=False):
        def __new__(cls, *args: object) -> object:
            calls.append(cls)

            return super().__new__(cls, *args)

    copier(Recording(1, "gone"))

    assert calls == [Recording, Recording]


@extends_an_exception_from_an_extension_module
@every_copier
def test_a_copy_leaves_a_value_unset_that_the_constructor_sets(
    copier: Callable[[BaseException], BaseException],
) -> None:
    class Named(ssl.SSLError, Struct, frozen=False):
        def __new__(cls, *args: object) -> object:
            created = super().__new__(cls, *args)
            created.filename = "constructed"

            return created

    error = Named(1, "gone")
    del error.filename

    assert copier(error).filename is None


@every_copier
def test_a_copy_calls_no_python_init_of_a_class_with_a_dotted_name(
    copier: Callable[[BaseException], BaseException],
) -> None:
    class Dotted(Exception):
        def __init__(self, first: int, second: int) -> None:
            super().__init__(f"{first} {second}")

    Dotted.__name__ = "package.Dotted"

    class Raised(Dotted, Struct, frozen=False):
        pass

    assert copier(Raised(1, 2)).args == ("1 2",)


@pytest.mark.parametrize("build", [without_fields, with_an_own_init])
def test_a_deepcopy_hook_reads_the_stored_values_of_the_copy(
    build: Callable[[type[BaseException], bool], BaseException],
) -> None:
    class ReadsTheError:
        def __init__(self) -> None:
            self.read: list[object] = []

        def __deepcopy__(self, memo: dict[int, object]) -> object:
            copied = ReadsTheError()
            copied.read = [(value.errno, value.args) for value in memo.values() if isinstance(value, OSError)]

            return copied

    error = build(OSError, False)
    error.hook = ReadsTheError()

    assert copy.deepcopy(error).hook.read == [(2, (2, "missing"))]


@pytest.mark.parametrize("holding", [lambda error: {error}, lambda error: {error: 1}], ids=["set", "dict"])
def test_a_deepcopy_is_hashed_with_the_values_it_stores(holding: Callable[[BaseException], object]) -> None:
    class Hashed(OSError, Struct, frozen=False, eq=False):
        related: object = None

        def __new__(cls, *args: object) -> object:
            return super().__new__(cls, *args)

        def __hash__(self) -> int:
            return hash((self.errno, self.args))

    error = Hashed(2, "missing")
    error.related = holding(error)
    copied = copy.deepcopy(error)

    assert copied is not error
    assert copied in copied.related


class Slotted(OSError):
    __slots__ = ("detail",)


@every_copier
def test_a_copy_with_slots_and_weak_references_calls_no_own_new(
    copier: Callable[[BaseException], BaseException],
) -> None:
    class Parent(Slotted, Struct, frozen=False, weakref=True):
        status: int = 0

        def __new__(cls, status: int, reason: str) -> object:
            instance = super().__new__(cls, f"{status} {reason}")
            instance.status = status
            instance.detail = reason

            return instance

    class HttpError(Parent):
        status: int = 0

    copied = copier(HttpError(404, "gone"))

    assert (copied.status, copied.detail, copied.args) == (404, "gone", ("404 gone",))


@every_copier
def test_a_unicode_error_with_assigned_args_is_copied(copier: Callable[[BaseException], BaseException]) -> None:
    error = without_fields(UnicodeDecodeError, False)
    error.args = ("replaced",)
    copied = copier(error)

    assert copied.args == ("replaced",)
    assert str(copied) == str(error)


def with_notes_and_a_dict(error: BaseException) -> BaseException:
    vars(error).update(__notes__=["note"], extra=1)

    return error


CHANGES: dict[Callable[[type[BaseException], bool], BaseException], dict[str, object]] = {
    without_fields: {},
    with_the_object_init: {"status": 9},
}

every_replaced_shape = pytest.mark.parametrize(
    ("build", "frozen"),
    [(without_fields, False), (with_the_object_init, False), (with_the_object_init, True)],
)


@every_replaced_shape
@pytest.mark.parametrize("exception", STORING_EXCEPTIONS)
def test_a_replace_keeps_every_member_the_exception_stores(
    exception: type[BaseException],
    build: Callable[[type[BaseException], bool], BaseException],
    frozen: bool,
) -> None:
    error = with_notes_and_a_dict(build(exception, frozen))
    stored = {
        name: store_a_distinct_value(error, member, position)
        for position, (name, member) in enumerate(stored_members(exception).items())
    }
    replaced = replace(error, **CHANGES[build])

    assert replaced is not error
    assert {name: getattr(replaced, name) for name in stored} == stored
    assert vars(replaced) == vars(error)


@every_replaced_shape
@pytest.mark.parametrize("written", [0, 7])
def test_a_replace_keeps_the_characters_written(
    written: int, build: Callable[[type[BaseException], bool], BaseException], frozen: bool
) -> None:
    error = build(BlockingIOError, frozen)
    OSError.characters_written.__set__(error, written)

    assert replace(error, **CHANGES[build]).characters_written == written


@every_replaced_shape
def test_a_replace_leaves_unset_values_unset(
    build: Callable[[type[BaseException], bool], BaseException], frozen: bool
) -> None:
    error = build(OSError, frozen)
    OSError.errno.__delete__(error)
    replaced = replace(error, **CHANGES[build])

    assert replaced.errno is None
    assert hasattr(replaced, "characters_written") is hasattr(error, "characters_written")


@every_replaced_shape
def test_a_replace_leaves_the_state_of_the_raise_behind(
    build: Callable[[type[BaseException], bool], BaseException], frozen: bool
) -> None:
    error = build(OSError, frozen)

    with pytest.raises(OSError):
        try:
            raise KeyError
        except KeyError as cause:
            raise error from cause

    replaced = replace(error, **CHANGES[build])

    assert error.__traceback__ is not None
    assert error.__context__ is error.__cause__ is not None
    assert (replaced.__traceback__, replaced.__context__, replaced.__cause__) == (None, None, None)
    assert replaced.__suppress_context__ is False


@every_shape
def test_a_frozen_exception_replaced_without_a_change_is_the_same_object(
    build: Callable[[type[BaseException], bool], BaseException],
) -> None:
    error = build(OSError, True)

    assert replace(error) is error


def test_the_args_of_a_replaced_exception_follow_its_fields() -> None:
    assert replace(with_the_object_init(OSError, False), status=9).args == (9,)


def test_a_post_init_reads_the_stored_values_and_its_own_win() -> None:
    read: list[object] = []

    class Hooked(OSError, Struct, frozen=False):
        status: int
        __init__ = object.__init__

        def __post_init__(self) -> None:
            read.append((self.status, self.errno, self.filename))
            self.filename = "assigned"

    error = Hooked(404)
    error.errno = 2
    error.filename = "original"
    read.clear()
    replaced = replace(error, status=9)

    assert read == [(9, 2, "original")]
    assert (replaced.errno, replaced.filename) == (2, "assigned")


def test_a_replace_runs_the_new_of_a_plain_base() -> None:
    calls: list[tuple[object, ...]] = []

    class Creates:
        def __new__(cls, *args: object) -> object:
            calls.append(args)

            return super().__new__(cls, *args)

    class Created(Creates, OSError, Struct, frozen=False):
        pass

    error = Created(2, "missing")
    replaced = replace(error)

    assert calls == [(2, "missing"), (2, "missing")]
    assert (replaced.errno, replaced.args) == (2, (2, "missing"))


def test_a_replace_that_calls_no_own_new_keeps_the_stored_values() -> None:
    error = with_an_own_new(OSError, False)
    error.args = ()
    replaced = replace(error, status=9)

    assert (replaced.status, replaced.errno, replaced.strerror, replaced.args) == (9, 2, "missing", ())


def test_a_unicode_error_with_assigned_args_is_replaced() -> None:
    error = without_fields(UnicodeDecodeError, False)
    error.args = ("replaced",)
    replaced = replace(error)

    assert (replaced.args, replaced.reason) == (("replaced",), "why")


@extends_an_exception_from_an_extension_module
def test_a_replace_of_an_exception_from_an_extension_keeps_the_stored_values() -> None:
    class Failed(ssl.SSLError, Struct, frozen=False):
        pass

    error = Failed(1, "gone", "file")
    error.filename2 = "other"
    replaced = replace(error)

    assert (replaced.args, replaced.errno, replaced.filename, replaced.filename2) == (
        (1, "gone"),
        1,
        "file",
        "other",
    )


def test_a_replace_releases_the_values_it_stored() -> None:
    value = object()
    error = Missing("message", name=value)
    before = sys.getrefcount(value)

    for _ in range(100):
        replace(error)

    assert sys.getrefcount(value) == before


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_a_replace_runs_the_own_init_of_a_group() -> None:
    calls: list[tuple[object, ...]] = []

    class Initialized(builtins.ExceptionGroup, Struct, frozen=False):
        def __init__(self, *args: object) -> None:
            calls.append(args)

    members = [ValueError()]
    replace(Initialized("message", members))

    assert calls == [("message", members), ("message", members)]


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_a_replace_of_the_members_of_a_group_leaves_their_repr_alone() -> None:
    calls: list[BaseException] = []

    class Recorded(Exception):
        def __repr__(self) -> str:
            calls.append(self)

            return "Recorded()"

    class Fielded(builtins.ExceptionGroup, Struct, frozen=False):
        message: str
        exceptions: list[Exception]

    error = Fielded("message", [ValueError()])
    error.args = ("assigned",)
    members = [Recorded()]

    assert replace(error, exceptions=members).args == ("message", members)
    assert calls == []


def test_a_replace_runs_an_init_assigned_to_the_class() -> None:
    calls: list[tuple[object, ...]] = []

    class Failed(OSError, Struct, frozen=False):
        pass

    def init(self: OSError, *args: object) -> None:
        calls.append(args)
        OSError.__init__(self, *args)

    Failed.__init__ = init
    replace(Failed(2, "missing"))

    assert calls == [(2, "missing"), (2, "missing")]


def test_a_replace_of_a_field_leaves_no_errno_of_an_own_new_that_it_skips() -> None:
    class Numbered(OSError, Struct):
        code: int
        reason: str
        __init__ = object.__init__

        def __new__(cls, code: int, reason: str) -> object:
            return super().__new__(cls, code, reason)

    error = Numbered(2, "gone")
    replaced = replace(error, code=13)

    assert error.errno == 2
    assert (replaced.code, replaced.args, replaced.errno, replaced.strerror) == (13, (13, "gone"), None, None)


def test_a_replace_without_fields_keeps_what_an_own_new_stored() -> None:
    class Created(OSError, Struct, frozen=False):
        __init__ = object.__init__

        def __new__(cls) -> object:
            return super().__new__(cls, 2, "gone")

    error = Created()
    error.filename = "assigned"
    replaced = replace(error)

    assert replaced is not error
    assert (replaced.errno, replaced.filename) == (2, "assigned")


def test_a_replace_keeps_the_stored_values_after_an_assigned_init_is_deleted() -> None:
    class Failed(OSError, Struct, frozen=False):
        pass

    Failed.__init__ = lambda self, *args: None
    del Failed.__init__
    error = Failed(2, "missing")
    error.filename = "assigned"

    assert replace(error).filename == "assigned"
