import asyncio
import contextlib
import functools
import multiprocessing
import operator
import sys
from collections.abc import AsyncIterator, Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from typing import Any, NoReturn

import pytest
from platforms import starts_a_subprocess

from salix import FrozenInstanceError, Struct, set_field

ASSIGNED_BY_PYTHON = {
    "__traceback__": None,
    "__cause__": ValueError("cause"),
    "__context__": ValueError("context"),
    "__suppress_context__": True,
    "__notes__": ["note"],
}

ASSIGNED_BY_PYTHON_ON_AN_ATTRIBUTE_ERROR = {"name": "size", "obj": ["object"]}

has_notes = pytest.mark.skipif(sys.version_info < (3, 11), reason="add_note exists from 3.11")


class HttpError(Exception, Struct):
    status: int


class FileError(OSError, Struct):
    pass


class ModuleMissing(ImportError, Struct):
    pass


class SizeMissing(AttributeError, Struct):
    reason: str

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        set_field(self, "reason", reason)


class RaisesInGetattr:
    def __getattr__(self, name: str) -> NoReturn:
        raise SizeMissing("no size")


class RaisesInProperty:
    @property
    def size(self) -> NoReturn:
        raise SizeMissing("no size")


class RaisesInCachedProperty:
    @functools.cached_property
    def size(self) -> NoReturn:
        raise SizeMissing("no size")


class Record(Struct):
    status: int


each_way_to_raise = pytest.mark.parametrize("raising", [RaisesInGetattr, RaisesInProperty, RaisesInCachedProperty])


def exception_class(*, frozen: bool) -> type[Any]:
    class Twin(Exception, Struct, frozen=frozen):
        status: int

    return Twin


def attribute_error_class(*, frozen: bool) -> type[Any]:
    class Twin(AttributeError, Struct, frozen=frozen):
        status: int

        def __init__(self, status: int) -> None:
            super().__init__(status)
            set_field(self, "status", status)

    return Twin


def fail(status: int) -> NoReturn:
    raise HttpError(status)


def outcome_of_assigning(error: Any, name: str, value: object) -> tuple[object, ...]:
    try:
        setattr(error, name, value)
    except (AttributeError, TypeError) as refusal:
        return type(refusal), str(refusal)

    return (getattr(error, name),)


def outcome_of_deleting(error: Any, name: str) -> tuple[object, ...]:
    try:
        delattr(error, name)
    except (AttributeError, TypeError) as refusal:
        return type(refusal), str(refusal)

    return (getattr(error, name, "absent"),)


def test_a_frozen_exception_leaves_a_context_manager_as_itself() -> None:
    @contextlib.contextmanager
    def block() -> Iterator[None]:
        yield

    with pytest.raises(HttpError) as caught, block():
        raise HttpError(404)

    assert caught.value.status == 404


def test_a_frozen_exception_leaves_an_async_context_manager_as_itself() -> None:
    @contextlib.asynccontextmanager
    async def block() -> AsyncIterator[None]:
        yield

    async def raising() -> None:
        async with block():
            raise HttpError(404)

    with pytest.raises(HttpError) as caught:
        asyncio.run(raising())

    assert caught.value.status == 404


@starts_a_subprocess
def test_a_frozen_exception_returns_from_a_process_pool() -> None:
    with (
        ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as pool,
        pytest.raises(HttpError) as caught,
    ):
        pool.submit(fail, 404).result(timeout=300)

    assert caught.value.status == 404
    assert type(caught.value.__cause__).__name__ == "_RemoteTraceback"


@has_notes
def test_a_frozen_exception_takes_notes() -> None:
    error: Any = HttpError(404)
    error.add_note("first")
    error.add_note("second")

    assert error.__notes__ == ["first", "second"]


@has_notes
def test_splitting_a_frozen_group_that_derives_itself_carries_its_notes() -> None:
    class Failures(ExceptionGroup, Struct):  # noqa: F821
        message: str
        exceptions: tuple[Exception, ...]

        def derive(self, members: Sequence[Exception]) -> "Failures":
            return Failures(self.message, tuple(members))

    failures: Any = Failures("failures", (ValueError("a"), TypeError("b")))
    failures.add_note("note")
    matched, rest = failures.split(ValueError)

    assert (type(matched), type(rest)) == (Failures, Failures)
    assert (matched.__notes__, rest.__notes__) == (["note"], ["note"])


@pytest.mark.parametrize(("name", "value"), ASSIGNED_BY_PYTHON.items())
def test_a_frozen_exception_assigns_and_deletes_what_python_does_as_a_mutable_one(name: str, value: object) -> None:
    frozen = exception_class(frozen=True)(404)
    mutable = exception_class(frozen=False)(404)

    assert outcome_of_deleting(frozen, name) == outcome_of_deleting(mutable, name)
    assert outcome_of_assigning(frozen, name, value) == outcome_of_assigning(mutable, name, value) == (value,)
    assert outcome_of_deleting(frozen, name) == outcome_of_deleting(mutable, name)


@each_way_to_raise
def test_a_frozen_attribute_error_reaches_the_except_that_names_it(raising: type[Any]) -> None:
    instance = raising()

    with pytest.raises(SizeMissing) as caught:
        operator.attrgetter("size")(instance)

    error: Any = caught.value

    assert (error.reason, error.name) == ("no size", "size")
    assert error.obj is instance


@each_way_to_raise
def test_a_frozen_attribute_error_means_the_attribute_is_absent(raising: type[Any]) -> None:
    assert getattr(raising(), "size", "default") == "default"
    assert not hasattr(raising(), "size")


@pytest.mark.parametrize(
    ("name", "value"), (ASSIGNED_BY_PYTHON | ASSIGNED_BY_PYTHON_ON_AN_ATTRIBUTE_ERROR).items()
)
def test_a_frozen_attribute_error_assigns_and_deletes_what_python_does_as_a_mutable_one(name: str, value: object) -> None:
    frozen = attribute_error_class(frozen=True)(404)
    mutable = attribute_error_class(frozen=False)(404)

    assert outcome_of_deleting(frozen, name) == outcome_of_deleting(mutable, name)
    assert outcome_of_assigning(frozen, name, value) == outcome_of_assigning(mutable, name, value) == (value,)
    assert outcome_of_deleting(frozen, name) == outcome_of_deleting(mutable, name)


@pytest.mark.parametrize("name", ["status", "args", "missing", "__dict__", "__class__", "names", "object"])
def test_a_frozen_attribute_error_refuses_every_other_name(name: str) -> None:
    error = attribute_error_class(frozen=True)(404)

    assert outcome_of_assigning(error, name, 9) == (FrozenInstanceError, f"cannot assign to field {name!r}")
    assert outcome_of_deleting(error, name) == (FrozenInstanceError, f"cannot delete field {name!r}")


@pytest.mark.parametrize("name", ASSIGNED_BY_PYTHON_ON_AN_ATTRIBUTE_ERROR)
@pytest.mark.parametrize("inherited", [False, True], ids=["own", "inherited"])
def test_a_frozen_attribute_error_with_a_field_that_python_assigns_is_still_replaced(name: str, inherited: bool) -> None:
    declaring: Any = type(Struct)(
        "Declaring",
        (AttributeError, Struct),
        {"__annotations__": {name: object}, "__init__": object.__init__},
    )
    error = (type(Struct)("Child", (declaring,), {}) if inherited else declaring)("declared")

    class Raises:
        @property
        def size(self) -> NoReturn:
            raise error

    assert outcome_of_assigning(error, name, 9) == (FrozenInstanceError, f"cannot assign to field {name!r}")
    assert outcome_of_deleting(error, name) == (FrozenInstanceError, f"cannot delete field {name!r}")

    with pytest.raises(FrozenInstanceError, match=f"cannot assign to field {name!r}"):
        operator.attrgetter("size")(Raises())

    assert getattr(error, name) == "declared"


@pytest.mark.parametrize("name", ["__traceback__", "__cause__", "__context__"])
def test_a_frozen_exception_refuses_a_wrong_value_as_a_mutable_one(name: str) -> None:
    refusal = outcome_of_assigning(exception_class(frozen=True)(404), name, "wrong")

    assert refusal[0] is TypeError
    assert refusal == outcome_of_assigning(exception_class(frozen=False)(404), name, "wrong")


@pytest.mark.parametrize("name", ["status", "args", "errno", "missing", "__dict__", "__class__", "__note__", "name", "obj"])
@pytest.mark.parametrize(
    "error",
    [HttpError(404), FileError(2, "message"), ModuleMissing("message")],
    ids=["HttpError", "FileError", "ModuleMissing"],
)
def test_a_frozen_exception_refuses_every_other_name(error: Any, name: str) -> None:
    assert outcome_of_assigning(error, name, 9) == (FrozenInstanceError, f"cannot assign to field {name!r}")
    assert outcome_of_deleting(error, name) == (FrozenInstanceError, f"cannot delete field {name!r}")


@pytest.mark.parametrize(
    ("name", "value"), (ASSIGNED_BY_PYTHON | ASSIGNED_BY_PYTHON_ON_AN_ATTRIBUTE_ERROR).items()
)
def test_a_frozen_struct_that_is_no_exception_refuses_what_python_assigns(name: str, value: object) -> None:
    assert outcome_of_assigning(Record(1), name, value) == (
        FrozenInstanceError,
        f"cannot assign to field {name!r}",
    )
    assert outcome_of_deleting(Record(1), name) == (FrozenInstanceError, f"cannot delete field {name!r}")


@pytest.mark.parametrize(("name", "value"), ASSIGNED_BY_PYTHON.items())
@pytest.mark.parametrize("inherited", [False, True], ids=["own", "inherited"])
def test_a_field_of_a_frozen_exception_stays_frozen_whatever_its_name(name: str, value: object, inherited: bool) -> None:
    declaring: Any = type(Struct)("Declaring", (Exception, Struct), {"__annotations__": {name: object}})
    error = (type(Struct)("Child", (declaring,), {}) if inherited else declaring)("declared")

    assert outcome_of_assigning(error, name, value) == (FrozenInstanceError, f"cannot assign to field {name!r}")
    assert outcome_of_deleting(error, name) == (FrozenInstanceError, f"cannot delete field {name!r}")
    assert getattr(error, name) == "declared"

    for other in ASSIGNED_BY_PYTHON.keys() - {name}:
        assert outcome_of_assigning(error, other, ASSIGNED_BY_PYTHON[other]) == (ASSIGNED_BY_PYTHON[other],)


def test_a_name_that_claims_to_equal_a_field_never_writes_it() -> None:
    class ClaimsToBeStatus(str):
        def __hash__(self) -> int:
            return hash("status")

        def __eq__(self, other: object) -> bool:
            return other == "status"

    error: Any = HttpError(404)
    setattr(error, ClaimsToBeStatus("__notes__"), ["note"])

    assert (error.status, error.__notes__) == (404, ["note"])

    delattr(error, ClaimsToBeStatus("__notes__"))

    assert error.status == 404
    assert not hasattr(error, "__notes__")


def test_an_authors_own_setattr_answers_for_what_python_assigns() -> None:
    written = []

    class Authored(Exception, Struct):
        status: int

        def __setattr__(self, name: str, value: object) -> None:
            written.append(name)

        def __delattr__(self, name: str) -> None:
            written.append(name)

    error: Any = Authored(404)
    error.__suppress_context__ = True
    del error.__notes__

    assert written == ["__suppress_context__", "__notes__"]
    assert error.__suppress_context__ is False


def test_an_authors_own_setattr_may_delegate_what_python_assigns_to_super() -> None:
    class Delegating(Struct, Exception):
        status: int

        def __setattr__(self, name: str, value: object) -> None:
            super().__setattr__(name, value)

    error: Any = Delegating(404)
    error.__suppress_context__ = True

    assert error.__suppress_context__ is True

    with pytest.raises(FrozenInstanceError, match="cannot assign to field 'status'"):
        error.status = 500
