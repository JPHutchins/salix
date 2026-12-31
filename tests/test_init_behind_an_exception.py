import builtins
import copy
import inspect
import sys
from collections.abc import Callable
from typing import NamedTuple, Protocol

import pytest

from salix import Struct, from_mapping, replace, set_field

WITHOUT_AN_INIT_OF_ITS_OWN = tuple(
    exception
    for exception in vars(builtins).values()
    if isinstance(exception, type)
    and issubclass(exception, (ImportError, NameError, OSError, SyntaxError))
    and "__init__" not in vars(exception)
)

EACH_WITHOUT_AN_INIT = pytest.mark.parametrize("exception", WITHOUT_AN_INIT_OF_ITS_OWN)
BOTH_ORDERS = pytest.mark.parametrize("struct_first", [False, True], ids=["struct last", "struct first"])
EACH_FROZEN = pytest.mark.parametrize("frozen", [False, True], ids=["mutable", "frozen"])
WHERE_PYTHON_RUNS_IT = pytest.mark.skipif(
    TimeoutError not in WITHOUT_AN_INIT_OF_ITS_OWN, reason="TimeoutError has an __init__ of its own"
)

ONE_FIELD: dict[str, object] = {"__annotations__": {"status": int}}
TWO_FIELDS: dict[str, object] = {"__annotations__": {"status": int, "detail": str}}


def refusal_naming(exception: type) -> str:
    return (
        f"a struct with fields cannot leave its construction to {exception.__name__}.__init__: "
        "it takes the constructor's arguments and the fields never receive them; "
        "define __init__ in Python and set the fields with set_field"
    )


def ordered(struct_first: bool, *bases: type) -> tuple[type, ...]:
    return (Struct, *bases) if struct_first else (*bases, Struct)


def behind(exception: type, init: object) -> type:
    return type("Behind", (exception.__base__,), {"__init__": init})


def setting_the_status(self: object, *arguments: object) -> None:
    set_field(self, "status", 404)


@pytest.mark.skipif(sys.version_info < (3, 14), reason="each built-in exception has an __init__ until 3.14")
def test_the_exceptions_without_an_init_of_their_own_are_tested() -> None:
    assert {TimeoutError, ModuleNotFoundError, UnboundLocalError, IndentationError, TabError} <= set(
        WITHOUT_AN_INIT_OF_ITS_OWN
    )


@BOTH_ORDERS
@EACH_WITHOUT_AN_INIT
def test_an_init_behind_an_exception_without_one_sets_the_field(
    exception: type[BaseException], struct_first: bool
) -> None:
    built = type(Struct)(
        "Built", ordered(struct_first, exception, behind(exception, setting_the_status)), ONE_FIELD
    )

    assert built("ignored").status == 404


@BOTH_ORDERS
def test_a_field_is_set_or_refused_as_python_runs_the_init(struct_first: bool) -> None:
    inheriting = behind(TimeoutError, setting_the_status)
    bases = ordered(struct_first, TimeoutError, inheriting)

    if type("Plain", (TimeoutError, inheriting), {}).__init__ is setting_the_status:
        assert type(Struct)("Built", bases, ONE_FIELD)().status == 404
    else:
        with pytest.raises(TypeError) as refused:
            type(Struct)("Refused", bases, ONE_FIELD)

        assert str(refused.value) == refusal_naming(TimeoutError)


class Placeholder(Protocol):
    pass


class PlaceholderStructMeta(type(Struct), type(Placeholder)):
    pass


@pytest.mark.parametrize("init", [OSError.__init__, Exception.__init__])
def test_a_built_in_init_behind_an_exception_is_refused(init: object) -> None:
    with pytest.raises(TypeError) as refused:
        type(Struct)("Refused", (TimeoutError, behind(TimeoutError, init), Struct), ONE_FIELD)

    assert str(refused.value) == refusal_naming(TimeoutError)


@pytest.mark.parametrize(
    "bases",
    [
        (type(Placeholder)("Placeholding", (Placeholder, OSError), {}),),
        (Placeholder, behind(TimeoutError, setting_the_status)),
    ],
    ids=["alone", "ahead of another __init__"],
)
def test_the_init_of_a_protocol_behind_an_exception_is_refused(bases: tuple[type, ...]) -> None:
    with pytest.raises(TypeError) as refused:
        PlaceholderStructMeta("Refused", (TimeoutError, *bases, Struct), ONE_FIELD)

    assert str(refused.value) == refusal_naming(TimeoutError)


class Observed(NamedTuple):
    result: object
    init_calls: list[tuple[object, ...]]


class Recorder(NamedTuple):
    init_calls: list[tuple[object, ...]]
    init: Callable[..., None]


def recorder() -> Recorder:
    init_calls: list[tuple[object, ...]] = []

    def __init__(self: BaseException, status: int, detail: str = "unknown") -> None:
        init_calls.append((status, detail))
        OSError.__init__(self, status, detail)
        set_field(self, "status", status)
        set_field(self, "detail", detail)

    return Recorder(init_calls, __init__)


def observed(recorded: Recorder, operation: Callable[[], object]) -> Observed:
    recorded.init_calls.clear()

    try:
        result = operation()
    except TypeError as error:
        return Observed(str(error), [*recorded.init_calls])

    return Observed(
        (result.status, result.detail, result.args, result.errno)
        if isinstance(result, BaseException)
        else result,
        [*recorded.init_calls],
    )


def operations(cls: type) -> dict[str, Callable[[], object]]:
    return {
        "signature": lambda: str(inspect.signature(cls)),
        "positional": lambda: cls(2, "missing"),
        "keyword": lambda: cls(status=2),
        "without arguments": cls,
        "copy": lambda: copy.copy(cls(2, "missing")),
        "deepcopy": lambda: copy.deepcopy(cls(2, "missing")),
        "replace": lambda: replace(cls(2, "missing"), status=3),
        "replace nothing": lambda: replace(cls(2, "missing")),
        "from_mapping": lambda: from_mapping(cls, {"status": 3}),
        "from_mapping of nothing": lambda: from_mapping(cls, {}),
    }


def itself(cls: type, frozen: bool) -> type:
    return cls


def below(cls: type, frozen: bool) -> type:
    return type(Struct)("Failed", (cls,), {}, frozen=frozen)


def below_with_a_new(cls: type, frozen: bool) -> type:
    return type(Struct)(
        "Failed", (cls,), {"__new__": lambda cls, *arguments, **keywords: OSError.__new__(cls)}, frozen=frozen
    )


@WHERE_PYTHON_RUNS_IT
@EACH_FROZEN
@pytest.mark.parametrize("derived", [itself, below, below_with_a_new])
def test_an_init_behind_an_exception_is_used_like_one_in_the_body(
    derived: Callable[[type, bool], type], frozen: bool
) -> None:
    recorded = recorder()
    from_behind = type(Struct)(
        "Failed", (TimeoutError, behind(TimeoutError, recorded.init), Struct), TWO_FIELDS, frozen=frozen
    )
    from_the_body = type(Struct)(
        "Failed", (TimeoutError, Struct), {**TWO_FIELDS, "__init__": recorded.init}, frozen=frozen
    )

    assert {
        name: observed(recorded, operation)
        for name, operation in operations(derived(from_behind, frozen)).items()
    } == {
        name: observed(recorded, operation)
        for name, operation in operations(derived(from_the_body, frozen)).items()
    }


@WHERE_PYTHON_RUNS_IT
def test_replace_and_from_mapping_run_the_init_behind_an_exception() -> None:
    recorded = recorder()
    failed = type(Struct)("Failed", (TimeoutError, behind(TimeoutError, recorded.init), Struct), TWO_FIELDS)

    assert observed(recorded, lambda: replace(failed(2), status=3)) == Observed(
        (3, "unknown", (3, "unknown"), 3), [(2, "unknown"), (3, "unknown")]
    )
    assert observed(recorded, lambda: from_mapping(failed, {"status": 3})) == Observed(
        (3, "unknown", (3, "unknown"), 3), [(3, "unknown")]
    )


def test_a_struct_without_fields_runs_the_init_that_python_runs_but_not_in_replace() -> None:
    calls: list[object] = []
    inheriting = behind(TimeoutError, lambda self, *arguments: calls.append(arguments))
    type("Plain", (TimeoutError, inheriting), {})(2, "missing")
    expected = [*calls]
    calls.clear()
    fieldless = type(Struct)("Fieldless", (TimeoutError, inheriting, Struct), {}, frozen=False)

    replaced = replace(fieldless(2, "missing"))

    assert type(replaced) is fieldless
    assert calls == expected


def with_a_class_behind(init: object) -> tuple[type, ...]:
    return (TimeoutError, behind(TimeoutError, init), Struct)


def with_a_struct_behind(init: object) -> tuple[type, ...]:
    return (TimeoutError, type(Struct)("Behind", (OSError, Struct), {"__init__": init}))


def below_a_struct_without_fields(init: object) -> tuple[type, ...]:
    return (type(Struct)("Fieldless", with_a_class_behind(init), {}),)


@pytest.mark.parametrize("bases", [with_a_class_behind, with_a_struct_behind, below_a_struct_without_fields])
def test_replace_beside_a_new_that_drops_the_arguments_leaves_the_init_behind_an_exception_alone(
    bases: Callable[[object], tuple[type, ...]],
) -> None:
    calls: list[object] = []

    def __new__(cls: type, *arguments: object) -> object:
        instance = OSError.__new__(cls)
        set_field(instance, "status", 404)

        return instance

    built = type(Struct)(
        "Built",
        bases(lambda self, *arguments, **keywords: calls.append(arguments)),
        {**ONE_FIELD, "__new__": __new__},
    )
    instance = built()
    calls.clear()

    assert (instance.status, replace(instance, status=500).status, calls) == (404, 500, [])


def test_an_init_behind_a_recursion_error_is_left_to_the_struct() -> None:
    calls: list[object] = []
    bases = (
        RecursionError,
        behind(RecursionError, lambda self, *arguments: calls.append(arguments)),
        Struct,
    )
    built = type(Struct)("Built", bases, ONE_FIELD)
    fieldless = type(Struct)("Fieldless", bases, {})

    with pytest.raises(TypeError, match="takes at most 0 positional arguments"):
        fieldless(404)

    assert (built(404).status, built(404).args, fieldless().args, calls) == (404, (404,), (), [])
