import functools
import importlib
import sys
import warnings
from collections import deque
from collections.abc import Callable
from importlib.util import find_spec

import pytest
from platforms import printed_by_a_fresh_interpreter, starts_a_subprocess

from salix import Struct, from_mapping, replace, set_field

DEPRECATIONS: tuple[type, ...] = tuple(
    {
        id(decorator): decorator
        for name in ("warnings", "typing_extensions")
        if find_spec(name) is not None
        and (decorator := getattr(importlib.import_module(name), "deprecated", None)) is not None
    }.values()
)

pytestmark = pytest.mark.filterwarnings("ignore:old:DeprecationWarning")

EACH_DEPRECATION = pytest.mark.parametrize(
    "deprecated", DEPRECATIONS, ids=[decorator.__module__ for decorator in DEPRECATIONS]
)
EACH_BUILT_IN = pytest.mark.parametrize("built_in", [OSError, ImportError, dict, deque])


def directly(deprecated: type, built_in: type) -> type:
    return deprecated("old")(type("Old", (built_in,), {}))


def twice(deprecated: type, built_in: type) -> type:
    return deprecated("older")(directly(deprecated, built_in))


def from_a_base(deprecated: type, built_in: type) -> type:
    return type("Below", (directly(deprecated, built_in),), {})


def on_a_struct(deprecated: type, built_in: type) -> type:
    return deprecated("old")(type(Struct)("Old", (built_in, Struct), {}))


def twice_claiming_the_built_in_new(deprecated: type, built_in: type) -> type:
    old = twice(deprecated, built_in)
    old.__new__ = staticmethod(functools.wraps(built_in.__new__)(old.__new__))

    return old


def claiming_an_authors_new(deprecated: type, built_in: type) -> type:
    old = directly(deprecated, built_in)
    old.__new__ = staticmethod(functools.wraps(setting_the_field(built_in))(old.__new__))

    return old


@pytest.mark.skipif(sys.version_info < (3, 13), reason="warnings.deprecated exists from 3.13")
def test_the_decorator_of_the_standard_library_is_tested() -> None:
    assert vars(warnings)["deprecated"] in DEPRECATIONS


@EACH_DEPRECATION
@EACH_BUILT_IN
@pytest.mark.parametrize("default", [{}, {"x": 1}], ids=["required", "defaulted"])
@pytest.mark.parametrize(
    "base",
    [
        directly,
        twice,
        from_a_base,
        on_a_struct,
        twice_claiming_the_built_in_new,
        claiming_an_authors_new,
    ],
)
def test_a_field_on_a_deprecated_class_is_refused_as_without_the_decorator(
    deprecated: type, built_in: type, default: dict[str, object], base: Callable[[type, type], type]
) -> None:
    def refusal_of(extended: type) -> str:
        with pytest.raises(TypeError) as refused:
            type(Struct)("Refused", (extended, Struct)[: 1 if issubclass(extended, Struct) else 2], {
                "__annotations__": {"x": int},
                **default,
            })

        return str(refused.value)

    assert refusal_of(base(deprecated, built_in)) == refusal_of(built_in)


@EACH_DEPRECATION
def test_a_field_on_a_deprecated_value_error_is_set(deprecated: type) -> None:
    class Failed(directly(deprecated, ValueError), Struct):
        x: int

    assert Failed(7).x == 7


@EACH_DEPRECATION
@EACH_BUILT_IN
def test_a_python_init_on_a_deprecated_class_sets_the_field(deprecated: type, built_in: type) -> None:
    class Initialized(directly(deprecated, built_in), Struct):
        x: int

        def __init__(self) -> None:
            set_field(self, "x", 7)

    assert Initialized().x == 7


@EACH_DEPRECATION
def test_a_python_init_behind_a_deprecated_class_sets_the_field_where_python_runs_it(deprecated: type) -> None:
    class Behind(OSError):
        def __init__(self, *arguments: object) -> None:
            set_field(self, "x", 7)

    old = directly(deprecated, TimeoutError)
    namespace = {"__annotations__": {"x": int}}

    if type("Plain", (old, Behind), {}).__init__ is Behind.__init__:
        assert type(Struct)("Set", (old, Behind, Struct), namespace)().x == 7
    else:
        with pytest.raises(TypeError, match=r"cannot leave its construction to TimeoutError\.__init__"):
            type(Struct)("Refused", (old, Behind, Struct), namespace)


@EACH_DEPRECATION
def test_replace_and_from_mapping_keep_the_changes_behind_a_deprecated_class(deprecated: type) -> None:
    class Behind(OSError):
        def __init__(self, *arguments: object) -> None:
            set_field(self, "x", 7)

    old = directly(deprecated, TimeoutError)

    if type("Plain", (old, Behind), {}).__init__ is not Behind.__init__:
        pytest.skip("Python runs the __init__ of TimeoutError")

    built = type(Struct)("Set", (old, Behind, Struct), {"__annotations__": {"x": int}})

    assert replace(built(1), x=9).x == 9
    assert from_mapping(built, {"x": 9}).x == 9


def setting_the_field(built_in: type) -> Callable[..., object]:
    built_in_new = built_in.__new__

    def __new__(cls: type, *arguments: object) -> object:
        instance = built_in_new(cls)
        set_field(instance, "x", 7)

        return instance

    return __new__


@EACH_BUILT_IN
def test_an_authors_new_that_wraps_the_built_in_one_sets_the_field(built_in: type) -> None:
    class Wrapping(built_in, Struct):
        x: int
        __new__ = functools.wraps(built_in.__new__)(setting_the_field(built_in))

    assert Wrapping().x == 7


@EACH_DEPRECATION
@EACH_BUILT_IN
def test_an_authors_new_around_or_below_a_deprecation_sets_the_field(deprecated: type, built_in: type) -> None:
    old = directly(deprecated, built_in)
    author_new = setting_the_field(built_in)

    for base in (
        type("Around", (old,), {"__new__": functools.wraps(old.__new__)(author_new)}),
        deprecated("old")(type("Below", (built_in,), {"__new__": author_new})),
        deprecated("old")(
            type("Wrapping", (built_in,), {"__new__": functools.wraps(built_in.__new__)(author_new)})
        ),
        twice(deprecated, type("Below", (built_in,), {"__new__": author_new})),
    ):
        assert type(Struct)("Set", (base, Struct), {"__annotations__": {"x": int}})().x == 7


@EACH_DEPRECATION
@EACH_BUILT_IN
def test_a_deprecated_author_new_that_claims_to_wrap_the_built_in_one_sets_the_field(
    deprecated: type, built_in: type
) -> None:
    claims_the_built_in_one = functools.wraps(built_in.__new__)
    old = deprecated("old")(type("Old", (built_in,), {"__new__": setting_the_field(built_in)}))
    old.__new__ = staticmethod(claims_the_built_in_one(old.__new__))

    for base, author_new in (
        (built_in, {"__new__": claims_the_built_in_one(deprecated("old")(setting_the_field(built_in)))}),
        (built_in, {"__new__": deprecated("old")(claims_the_built_in_one(setting_the_field(built_in)))}),
        (old, {}),
    ):
        assert type(Struct)("Set", (base, Struct), {"__annotations__": {"x": int}, **author_new})().x == 7


def wrapping_itself(deprecated: type) -> type:
    old = directly(deprecated, dict)

    for cell in old.__new__.__closure__:
        if cell.cell_contents is dict.__new__:
            cell.cell_contents = old.__new__

    return old


@EACH_DEPRECATION
def test_an_error_while_a_deprecation_is_recognised_is_raised(
    deprecated: type, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Unreadable:
        @property
        def __call__(self) -> object:
            raise LookupError("unreadable")

    old = directly(deprecated, dict)
    monkeypatch.setattr(warnings, "deprecated", Unreadable(), raising=False)

    with pytest.raises(LookupError, match="unreadable"):
        type(Struct)("Refused", (old, Struct), {"__annotations__": {"x": int}})


@EACH_DEPRECATION
def test_a_deprecated_new_that_wraps_itself_ends_in_an_error(deprecated: type) -> None:
    with pytest.raises(RecursionError, match="a deprecated __new__ wraps too many others"):
        type(Struct)("Refused", (wrapping_itself(deprecated), Struct), {"__annotations__": {"x": int}})


@EACH_DEPRECATION
def test_a_struct_without_fields_does_not_ask_what_a_deprecated_new_wraps(deprecated: type) -> None:
    old = wrapping_itself(deprecated)

    class Fieldless(old, Struct):
        pass

    assert issubclass(Fieldless, old)


@starts_a_subprocess
@pytest.mark.skipif(sys.version_info < (3, 13), reason="warnings.deprecated exists from 3.13")
def test_the_type_of_the_init_outlives_the_code_that_a_deprecation_runs() -> None:
    assert (
        printed_by_a_fresh_interpreter(
            """
            import gc, sys, warnings
            import _elementtree
            from salix import Struct

            deprecated = warnings.deprecated
            Old = deprecated("old")(type("Old", (dict,), {}))
            Base = type("Base", (Old,), {"__init__": _elementtree.TreeBuilder.__init__})

            class Unloading:
                @property
                def __call__(self):
                    global _elementtree
                    if _elementtree is not None:
                        del Base.__init__
                        _elementtree = None
                        del sys.modules["_elementtree"]
                        gc.collect()
                    return deprecated.__call__

            warnings.deprecated = Unloading()
            try:
                type(Struct)("Refused", (Base, Struct), {"__annotations__": {"x": int}})
            except TypeError as refused:
                print("TreeBuilder.__init__" in str(refused))
            """,
            debugs_memory=True,
        )
        == "True"
    )


@starts_a_subprocess
def test_the_code_of_a_new_outlives_the_code_that_a_deprecation_runs() -> None:
    assert (
        printed_by_a_fresh_interpreter(
            """
            import gc, warnings
            from salix import Struct

            namespace = {}
            exec("def author_new(cls): return dict.__new__(cls)", namespace)
            author_new = namespace.pop("author_new")
            author_new.__deprecated__ = "old"

            def replacement(cls):
                return dict.__new__(cls)

            class Replacing:
                @property
                def __call__(self):
                    author_new.__code__ = replacement.__code__
                    gc.collect()
                    return replacement

            warnings.deprecated = Replacing()
            base = type("Base", (dict,), {"__new__": author_new})
            print(type(Struct)("Set", (base, Struct), {"__annotations__": {"x": int}}).__name__)
            """,
            debugs_memory=True,
        )
        == "Set"
    )
