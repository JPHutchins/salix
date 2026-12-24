import gc
import importlib.util
import inspect
import warnings
import weakref
from collections.abc import Callable, Mapping
from typing import Any, ClassVar, NamedTuple

from salix import Struct

OTHER_SETTER = {"__setattr__": "__delattr__", "__delattr__": "__setattr__"}


class ReplacesTheBasesWhenCompared:
    def __init__(self, name: str) -> None:
        self.hashed = hash(name)
        self.replace_the_bases: list[Callable[[], bool | None]] = []
        self.old_base_was_held: list[bool | None] = []

    def __hash__(self) -> int:
        return self.hashed

    def __eq__(self, other: object) -> bool:
        del other

        if self.replace_the_bases:
            self.old_base_was_held.append(self.replace_the_bases.pop()())

        return False


class Prepared(NamedTuple):
    key: ReplacesTheBasesWhenCompared
    base: type
    replace_the_bases: Callable[[], bool]


def print_whether_a_signature_holds_the_bases() -> None:
    prepared = base_with_a_key_like("__signature__")
    built: Any = type(Struct)("Built", (prepared.base, Struct), {"__annotations__": {"x": int}})
    prepared.key.replace_the_bases.append(prepared.replace_the_bases)
    print(built.__signature__, prepared.key.old_base_was_held)


def print_whether_a_class_build_holds_the_bases(setter: str) -> None:
    prepared = base_with_a_key_like(setter)
    sets_for_itself = type("SetsForItself", (prepared.base,), {"__slots__": (), OTHER_SETTER[setter]: refuse})
    prepared.key.replace_the_bases.append(prepared.replace_the_bases)
    built = type(Struct)("Built", (sets_for_itself, Struct), {"__annotations__": {"x": int}})
    print(built(1), prepared.key.old_base_was_held)


def print_whether_a_walk_holds_the_bases(walk: str) -> None:
    prepared = prepared_walk(WALKS[walk]())
    print(
        answer_of(lambda: type(Struct)("Built", *prepared.bases_and_namespace)),
        prepared.key.old_base_was_held,
    )


def print_whether_a_search_for_new_holds_bases_that_were_replaced_before() -> None:
    warnings.simplefilter("ignore", RuntimeWarning)
    first, second = ReplacesTheBasesWhenCompared("__new__"), ReplacesTheBasesWhenCompared("__new__")
    base = slotted("Base", (slotted("Before"),), {first: None})
    between = [slotted("Between", (slotted("Below"),), {second: None})]
    replace_the_bases_again = replacement(base, weakref.ref(between[0]), slotted("After"))

    def replace_the_bases() -> None:
        base.__bases__ = (between.pop(),)
        second.replace_the_bases.append(replace_the_bases_again)

    built = type(Struct)("Built", (base, Struct), {"armed": ArmsWhenNamed(first, replace_the_bases)})
    print(built(), second.old_base_was_held)


def print_whether_a_metaclass_walk_holds_the_bases() -> None:
    replace_the_bases: list[Callable[[], bool]] = []
    old_base_was_held: list[bool] = []

    class ReplacesTheBasesWhenAsked(type):
        def __getattribute__(cls, name: str) -> object:
            if name == "__new__" and replace_the_bases:
                old_base_was_held.append(replace_the_bases.pop()())

            return super().__getattribute__(name)

    def handing_new(metatype: Any, *given: Any, **options: object) -> Any:
        del options

        return type(Struct).__new__(metatype, *given)

    before: Any = ReplacesTheBasesWhenAsked("BeforeMetaclass", (type(Struct),), {})
    after: Any = ReplacesTheBasesWhenAsked("AfterMetaclass", (type(Struct),), {})
    metaclass: Any = ReplacesTheBasesWhenAsked("Metaclass", (before,), {"__new__": handing_new})
    parent = metaclass("Parent", (Struct,), {})
    replace_the_bases.append(replacement(metaclass, weakref.ref(before), after))
    del before
    print(answer_of(lambda: type(Struct)("Built", (parent,), {}, frozen=True)), old_base_was_held)


def print_whether_a_comparison_holds_the_bases_of_an_unplanned_class() -> None:
    replace_the_bases: list[Callable[[], bool]] = []
    old_base_was_held: list[bool] = []

    class BuildsOnOtherBases(type(Struct)):  # type: ignore[misc]
        def __new__(metatype, name: str, bases: Any, namespace: Any) -> Any:
            del bases
            built = struct_of(name, (struct_of("First"), struct_of("Second")), namespace)
            replace_the_bases.append(replacement(built, weakref.ref(built.__bases__[1]), struct_of("After")))

            return built

        def __eq__(cls, other: object) -> bool:
            del other

            if replace_the_bases:
                old_base_was_held.append(replace_the_bases.pop()())

            return True

        __hash__ = type.__hash__

    def struct_of(name: str, bases: tuple[type, ...] = (Struct,), namespace: Mapping[Any, object] = {}) -> Any:
        return type(Struct).__new__(BuildsOnOtherBases, name, bases, dict(namespace))

    given = (struct_of("GivenFirst"), struct_of("GivenSecond"))
    print(answer_of(lambda: type(Struct)("Built", given, {})), old_base_was_held)


def print_whether_a_signature_read_from_an_instance_holds_its_class() -> None:
    first, second = [mutable_class()], mutable_class()
    source = first[0](1)
    old_class = weakref.ref(first[0])
    held: list[bool] = []

    class ChangesTheClass(inspect.Parameter):
        def __init__(self, *given: Any, **named: Any) -> None:
            source.__class__ = second
            first.clear()
            gc.collect()
            held.append(old_class() is not None)
            super().__init__(*given, **named)

    inspect.Parameter = ChangesTheClass  # type: ignore[misc]
    print(source.__signature__, held)


class Walk(NamedTuple):
    name: str
    armed_by_the_search_for: str | None = None
    key_in: str = "Base"
    before: Mapping[Any, object] = {}
    base: Mapping[Any, object] = {}
    after: Mapping[Any, object] = {}
    later: Mapping[Any, object] = {}
    struct_bases: Callable[[], tuple[type, ...]] = lambda: (Struct,)
    annotations: Mapping[str, object] = {"x": int}
    starts_with_the_build: bool = False


class PreparedWalk(NamedTuple):
    key: ReplacesTheBasesWhenCompared
    bases_and_namespace: tuple[tuple[type, ...], dict[str, object]]


class ArmsWhenNamed(NamedTuple):
    key: ReplacesTheBasesWhenCompared
    replace_the_bases: Callable[[], bool | None]

    def __set_name__(self, owner: type, name: str) -> None:
        del owner, name
        self.key.replace_the_bases.append(self.replace_the_bases)


def prepared_walk(walk: Walk) -> PreparedWalk:
    warnings.simplefilter("ignore", RuntimeWarning)
    key = ReplacesTheBasesWhenCompared(walk.name)

    def with_the_key(name: str, namespace: Mapping[Any, object]) -> dict[Any, object]:
        return {**({key: None} if name == walk.key_in else {}), **namespace}

    before = slotted("Before", (), with_the_key("Before", walk.before))
    arming_key = (
        None
        if walk.armed_by_the_search_for is None
        else ReplacesTheBasesWhenCompared(walk.armed_by_the_search_for)
    )
    base = slotted(
        "Base",
        (before,),
        {**({} if arming_key is None else {arming_key: None}), **with_the_key("Base", walk.base)},
    )
    later = slotted("Later", (), with_the_key("Later", walk.later))
    replace_the_bases = replacement(base, weakref.ref(before), slotted("After", (), walk.after))

    def arm_the_key() -> None:
        key.replace_the_bases.append(replace_the_bases)

    arms = (
        ArmsWhenNamed(key, replace_the_bases)
        if arming_key is None
        else ArmsWhenNamed(arming_key, arm_the_key)
    )

    if walk.starts_with_the_build:
        arms.__set_name__(base, "armed")

    return PreparedWalk(
        key,
        (
            (base, later, *walk.struct_bases()),
            {"__annotations__": dict(walk.annotations), **({} if walk.starts_with_the_build else {"armed": arms})},
        ),
    )


def replacement(changed: Any, old_base: weakref.ref[type], after: type) -> Callable[[], bool]:
    def replace_the_bases() -> bool:
        type.__dict__["__bases__"].__set__(changed, (after,))
        gc.collect()

        return old_base() is not None

    return replace_the_bases


def answer_of(build: Callable[[], type]) -> str:
    try:
        return build().__name__
    except TypeError as refused:
        return str(refused).split(":")[0]


def two_struct_bases() -> tuple[type, ...]:
    return type(Struct)("First", (Struct,), {}), type(Struct)("Second", (Struct,), {})


def base_with_a_class_var() -> tuple[type, ...]:
    return (type(Struct)("Parent", (Struct,), {"__annotations__": {"constant": ClassVar[int]}, "constant": 1}),)


def init_of_a_built_in_that_nothing_else_keeps() -> object:
    found = importlib.util.find_spec("_struct")
    assert found is not None
    assert found.loader is not None
    module = importlib.util.module_from_spec(found)
    found.loader.exec_module(module)

    return module.Struct.__init__


WALKS: Mapping[str, Callable[[], Walk]] = {
    "the search for an inherited __eq__": lambda: Walk("__eq__", starts_with_the_build=True),
    "the search for an inherited __ne__": lambda: Walk(
        "__ne__", base={"__eq__": object.__eq__}, starts_with_the_build=True
    ),
    "the search for a default": lambda: Walk(
        "constant", struct_bases=base_with_a_class_var, annotations={"constant": int}
    ),
    "the search for a ClassVar": lambda: Walk("constant", struct_bases=base_with_a_class_var),
    "the class that rebinds a ClassVar": lambda: Walk(
        "constant", key_in="Before", before={"constant": 2}, struct_bases=base_with_a_class_var
    ),
    "the search for the comparisons": lambda: Walk("__eq__", struct_bases=two_struct_bases),
    "the search for a comparison in a body": lambda: Walk(
        "__eq__", armed_by_the_search_for="__ge__", struct_bases=two_struct_bases
    ),
    "the owner of a __repr__": lambda: Walk(
        "__lt__", key_in="Later", before={"__repr__": object.__str__}, struct_bases=two_struct_bases
    ),
    "the search for an __init__": lambda: Walk("__init__", before={"__init__": refuse}, after={"__init__": refuse}),
    "the search for the type that constructs": lambda: Walk(
        "__init__", armed_by_the_search_for="__new__", before={"__init__": refuse}, after={"__init__": refuse}
    ),
    "the type that constructs": lambda: Walk(
        "__init__",
        armed_by_the_search_for="__new__",
        before={"__init__": init_of_a_built_in_that_nothing_else_keeps()},
        after={"__init__": refuse},
    ),
    "the search for a __new__": lambda: Walk("__new__"),
    "the owner of a __new__": lambda: Walk(
        "__new__", key_in="Later", before={"__new__": refuse}, later={"__new__": refuse}
    ),
}


def refuse(self: object, *given: object) -> None:
    raise AttributeError(given)


def base_with_a_key_like(name: str) -> Prepared:
    warnings.simplefilter("ignore", RuntimeWarning)
    key = ReplacesTheBasesWhenCompared(name)
    before = slotted("Before")
    base = slotted("Base", (before,), {key: None})

    return Prepared(key, base, replacement(base, weakref.ref(before), slotted("After")))


def slotted(name: str, bases: tuple[type, ...] = (), namespace: Mapping[Any, object] = {}) -> Any:
    return type(name, bases, {"__slots__": (), **namespace})


def mutable_class() -> Any:
    return type(Struct)("Built", (Struct,), {"__annotations__": {"x": int}}, frozen=False)
