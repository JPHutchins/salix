import builtins
import sys
import warnings
from collections.abc import Callable
from contextlib import nullcontext
from typing import Any

import pytest

from salix import Struct

AUTHORS = ("own body", "Struct base", "mixin", "slotted mixin", "assigned later", "base changed later")
FORMS: dict[str, Callable[[Any], Any]] = {
    "position": lambda cls: cls(1, 2),
    "keyword": lambda cls: cls(y=2, x=1),
    "mixed": lambda cls: cls(1, y=2),
}
REFUSALS: dict[str, tuple[Callable[[Any], Any], str]] = {
    "given twice": (lambda cls: cls(1, x=2), "got multiple values for argument 'x'"),
    "unknown": (lambda cls: cls(1, z=2), "got an unexpected keyword argument 'z'"),
}
needs_groups = pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")


def new_that_presets(preset: object, *names: str) -> Callable[..., Any]:
    def __new__(cls: type[BaseException], *arguments: object, **keywords: object) -> BaseException:
        made = ValueError.__new__(cls, *arguments)

        for name in names:
            setattr(made, name, preset)

        return made

    return __new__


def failure(bases: tuple[type, ...], defaults: dict[str, object], **body: object) -> Any:
    return type(Struct)(
        "Failure",
        bases,
        {"__module__": __name__, "__annotations__": {"x": object, "y": object}, **defaults, **body},
        frozen=False,
    )


def failure_with_new(author: str, new: Callable[..., Any], base: type = ValueError, **defaults: object) -> Any:
    parent = type("Parent", (base,), {})
    mixin = type("Mixin", (), {"__new__": new})
    slotted = type("Slotted", (), {"__slots__": (), "__new__": new})

    if author == "own body":
        return failure((base, Struct), defaults, __new__=new)

    if author == "Struct base":
        return failure((failure((base, Struct), defaults, __new__=new),), defaults)

    if author == "mixin":
        return failure((mixin, base, Struct), defaults)

    if author == "slotted mixin":
        return failure((slotted, base, Struct), defaults)

    if author == "assigned later":
        assigned = failure((base, Struct), defaults)
        assigned.__new__ = new

        return assigned

    changed = failure((parent, Struct), defaults)
    parent.__new__ = new  # type: ignore[method-assign,assignment]

    return changed


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("author", AUTHORS)
def test_a_value_from_new_gives_way_to_the_callers_and_is_released(author: str, form: str) -> None:
    preset = object()
    cls = failure_with_new(author, new_that_presets(preset, "x", "y"))
    before = sys.getrefcount(preset)
    built = [FORMS[form](cls) for _ in range(100)]

    assert {(error.x, error.y) for error in built} == {(1, 2)}
    assert {error.args for error in built} == {(1, 2)}
    assert sys.getrefcount(preset) == before


@pytest.mark.parametrize("refusal", REFUSALS)
@pytest.mark.parametrize("author", AUTHORS)
def test_a_call_refused_after_new_set_the_fields_releases_them(author: str, refusal: str) -> None:
    preset = object()
    cls = failure_with_new(author, new_that_presets(preset, "x", "y"))
    build, message = REFUSALS[refusal]
    before = sys.getrefcount(preset)

    for _ in range(100):
        with pytest.raises(TypeError, match=rf"^Failure\(\) {message}$"):
            build(cls)

    assert sys.getrefcount(preset) == before


@pytest.mark.parametrize("defaults", [{}, {"x": "default", "y": "default"}])
def test_a_field_that_the_caller_leaves_out_keeps_the_value_from_new(defaults: dict[str, object]) -> None:
    preset = object()
    cls = failure_with_new("own body", new_that_presets(preset, "x", "y"), **defaults)
    before = sys.getrefcount(preset)

    assert [(error.x, error.y) for error in (cls(), cls(1), cls(y=2))] == [
        (preset, preset),
        (1, preset),
        (preset, 2),
    ]
    assert sys.getrefcount(preset) == before


def test_a_field_that_new_does_not_set_takes_its_default() -> None:
    error = failure_with_new("own body", new_that_presets("preset", "x"), x="default", y="default")(x=1)

    assert (error.x, error.y) == (1, "default")


@pytest.mark.parametrize("form", FORMS)
def test_an_instance_that_new_returns_again_takes_the_new_values(form: str) -> None:
    first, kept = object(), []

    def __new__(cls: type[BaseException], *arguments: object, **keywords: object) -> BaseException:
        kept.extend([] if kept else [ValueError.__new__(cls, *arguments)])

        return kept[0]

    cls = failure_with_new("own body", __new__)
    before = sys.getrefcount(first)

    assert cls(first, first) is FORMS[form](cls)
    assert (kept[0].x, kept[0].y, kept[0].args) == (1, 2, (1, 2))
    assert sys.getrefcount(first) == before

    for refused in ({"y": 3, "z": 4}, {"x": 3, "z": 4}):
        with pytest.raises(TypeError, match="unexpected keyword argument 'z'"):
            cls(**refused)

    with pytest.raises(TypeError, match="multiple values"):
        cls(3, x=4)

    assert (kept[0].x, kept[0].y, kept[0].args) == (1, 2, (1, 2))


def test_a_new_that_deletes_itself_gives_way_to_the_caller() -> None:
    def __new__(cls: type[BaseException], *arguments: object, **keywords: object) -> BaseException:
        del cls.__new__
        made: Any = ValueError.__new__(cls, *arguments)
        made.x = "preset"

        return made

    assert failure_with_new("own body", __new__)(x=1, y=2).args == (1, 2)


def deprecated(cls: Any) -> None:
    vars(warnings)["deprecated"]("old")(cls)


def forwarding(cls: Any) -> None:
    original = cls.__new__

    def __new__(cls: type[BaseException], *arguments: object, **keywords: object) -> object:
        return original(cls, *arguments, **keywords)

    cls.__new__ = __new__


def assigned_and_removed(cls: Any) -> None:
    cls.__new__ = lambda cls, *arguments, **keywords: None

    del cls.__new__


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("base", [OSError, pytest.param("ExceptionGroup", marks=needs_groups)], ids=str)
@pytest.mark.parametrize(
    "change",
    [
        pytest.param(
            deprecated,
            marks=pytest.mark.skipif(sys.version_info < (3, 13), reason="warnings.deprecated exists from 3.13"),
        ),
        forwarding,
        assigned_and_removed,
    ],
)
def test_a_new_that_only_forwards_or_is_gone_still_builds(change: Callable[[Any], None], base: Any, form: str) -> None:
    body = {"__init__": object.__init__} if base is OSError else {}
    cls = failure((OSError if base is OSError else vars(builtins)[base], Struct), {}, **body)
    change(cls)

    with pytest.warns(DeprecationWarning, match="old") if change is deprecated else nullcontext():
        error = FORMS[form](cls)

    assert (error.x, error.y, error.args) == (1, 2, (1, 2))


@needs_groups
@pytest.mark.parametrize("by_keyword", [False, True])
@pytest.mark.parametrize(
    "names",
    [("message",), ("message", "exceptions"), ("code", "exceptions"), ("exceptions", "message", "code")],
    ids="-".join,
)
def test_a_group_takes_the_callers_members_over_those_from_new(names: tuple[str, ...], by_keyword: bool) -> None:
    group: Any = vars(builtins)["ExceptionGroup"]
    preset, errors = object(), [ValueError(1)]
    given = {"message": "given", "exceptions": errors, "code": "given"}

    def __new__(cls: type[BaseException], *arguments: object, **keywords: object) -> BaseException:
        made: BaseException = group.__new__(cls, "from new", [ValueError(0)])

        for name in names:
            setattr(made, name, preset)

        return made

    cls = type(Struct)(
        "Group",
        (group, Struct),
        {"__module__": __name__, "__annotations__": dict.fromkeys(names, object), "__new__": __new__},
        frozen=False,
    )
    before = sys.getrefcount(preset)
    built = cls(**{name: given[name] for name in names}) if by_keyword else cls(*("given", errors, "given")[: len(names)])

    assert [getattr(built, name) for name in names] == [given[name] for name in names]
    assert sys.getrefcount(preset) == before


class Finalized:
    def __init__(self, act: Callable[[], object]) -> None:
        self.act = act

    def __del__(self) -> None:
        self.act()


def set_the_fields(error: Any) -> None:
    error.x = error.y = "late"


def delete_the_fields(error: Any) -> None:
    del error.x, error.y


def build_another(error: Any) -> None:
    assert type(error)(3, 4).args == (3, 4)


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize(
    ("act", "expected"),
    [
        (set_the_fields, ("late", "late")),
        (delete_the_fields, ("default", "default")),
        (build_another, (1, 2)),
    ],
)
def test_a_value_from_new_can_change_the_exception_as_it_is_released(
    act: Callable[[Any], None], expected: tuple[object, ...], form: str
) -> None:
    released: list[tuple[object, object]] = []

    def __new__(cls: type[BaseException], *arguments: object, **keywords: object) -> BaseException:
        made: Any = ValueError.__new__(cls, *arguments)

        def change() -> None:
            released.append((made.x, made.y))
            act(made)

        if not released:
            made.x = Finalized(change)

        return made

    error = FORMS[form](failure_with_new("own body", __new__, x="default", y="default"))

    assert released == [(1, 2)]
    assert (error.x, error.y, error.args) == (*expected, expected)


@pytest.mark.parametrize("through_init", [False, True])
def test_a_default_that_sets_its_field_while_it_is_copied_gives_way_to_that_value(
    through_init: bool,
) -> None:
    kept: list[Any] = []
    late = object()

    class SetsTheField:
        def __deepcopy__(self, memo: dict[int, object]) -> object:
            for made in kept:
                made.x = late

            return self

    def __new__(
        cls: type[BaseException], *arguments: object, **keywords: object
    ) -> BaseException:
        kept[:] = [ValueError.__new__(cls)]

        return kept[0]

    body = (
        {"__init__": lambda self, *arguments, **keywords: None} if through_init else {}
    )
    cls = failure(
        (ValueError, Struct), {"x": [SetsTheField()], "y": 2}, __new__=__new__, **body
    )
    before = sys.getrefcount(late)
    errors = [cls() for _ in range(100)]

    assert all(error.x is late for error in errors)

    errors.clear()
    kept.clear()

    assert sys.getrefcount(late) == before
