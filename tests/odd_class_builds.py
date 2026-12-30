import functools
import gc
import weakref
from collections.abc import Callable, Mapping
from typing import Any

from salix import Struct, field

LONG_NAME = "Built" * 12


class Plain:
    pass


class ResolvesItsEntries:
    def __mro_entries__(self, bases: tuple[object, ...]) -> tuple[type, ...]:
        del bases

        return (object,)


class RefusesToBeAsked:
    def __getattr__(self, name: str) -> object:
        raise ValueError(name)


NO_CLASSES: Mapping[str, Callable[[], object]] = {
    "a number": lambda: 5,
    "None": lambda: None,
    "a string": lambda: "Struct",
    "an object": object,
    "a generic alias": lambda: list[int],
    "an instance with __mro_entries__": ResolvesItsEntries,
    "an instance that fails when asked": RefusesToBeAsked,
    "an instance of a struct": Struct,
}


def print_whether_python_refuses_alike(no_class: str) -> None:
    base = NO_CLASSES[no_class]()

    print(
        *(
            refusal_of(type(Struct), (*before, base, *after)) == refusal_of(type, (*before, base, *after_for_type))
            for before, after, after_for_type in (
                ((), (Struct,), (Plain,)),
                ((Plain,), (Struct,), (Plain,)),
                ((), (), ()),
            )
        )
    )


def print_the_refusals_when_a_metaclass_drops_the_odd_base(metaclass_new: Callable[..., object]) -> None:
    parent = type(Struct).__new__(type("Drops", (type(Struct),), {"__new__": metaclass_new}), "Parent", (Struct,), {})

    for bases in ((object(), parent), (parent, object())):
        print(refusal_of(type(Struct), bases))


def build_from_the_classes(metatype: Any, name: str, bases: tuple[object, ...], namespace: Any) -> object:
    return type(Struct).__new__(metatype, name, tuple(base for base in bases if isinstance(base, type)), namespace)


def answer_with_a_number(*given: object) -> object:
    del given

    return 42


def print_the_refusal_of_a_field_under(key: object) -> None:
    print(refusal_of(type(Struct), (Struct,), {key: field()}))


def print_the_refusal_of_a_number_as_a_keyword(function: Callable[..., object], *given: object) -> None:
    called: Any = functools.partial(function, *given)
    called.keywords[5] = None

    try:
        print("accepted", called())
    except TypeError as refused:
        print(refused)


def print_whether_a_comparison_holds_the_name() -> None:
    built_before: list[Any] = []
    held: list[bool] = []

    class BuiltName(str):
        pass

    class RenamesTheClassWhenCompared(BuiltName):
        def __eq__(self, other: object) -> bool:
            old_name = weakref.ref(other)
            del other

            for built in built_before:
                built.__name__ = built.__qualname__ = "Renamed"

            gc.collect()
            held.append(old_name() is not None)

            return True

        __hash__ = str.__hash__

    class BuildsUnderItsOwnName(type(Struct)):  # type: ignore[misc]
        def __new__(metatype, name: str, *given: Any) -> Any:
            built = type(Struct).__new__(metatype, BuiltName(name), *given)
            built_before.append(built)

            return built

    parent = type(Struct).__new__(BuildsUnderItsOwnName, "Parent", (Struct,), {})
    built = type(Struct)(RenamesTheClassWhenCompared(LONG_NAME), (parent,), {})
    print(built.__name__, held)


def print_whether_a_build_holds_the_metaclass_of_a_base() -> None:
    metaclasses = [metaclass_that_builds("First")]
    parent, second = metaclasses[0]("Parent", (Struct,), {}), type(Struct)("Second", (Struct,), {})
    leaves = LeavesItsMetaclass(parent, weakref.ref(metaclasses[0]), metaclass_that_builds("Other"))
    key = ActsWhenCompared("__annotations__")
    namespace = {key: None, "__annotations__": {"x": int}}
    key.acts.append(lambda: (metaclasses.clear(), leaves()))
    print(type(Struct)("Built", (parent, second), namespace).__name__, leaves.held)


def print_whether_a_build_holds_the_metaclass_that_python_hands_it() -> None:
    first: Any = type("First", (type(Struct),), {})
    metaclasses = [type("Second", (first,), {})]
    parent = first("Parent", (Struct,), {"__init_subclass__": classmethod(lambda cls, **options: None)})
    leaves = LeavesItsMetaclass(parent, weakref.ref(metaclasses[0]), first)

    class LeavesWhenHashed(str):
        def __hash__(self) -> int:
            if not metaclasses and leaves.held == []:
                leaves()

            return str.__hash__(self)

        __eq__ = str.__eq__

    key = ActsWhenCompared("__annotations__")
    namespace = {key: None, "__annotations__": {"x": int}}
    options = {LeavesWhenHashed("option"): None}
    key.acts.append(lambda: setattr(parent, "__class__", metaclasses.pop()))
    print(type(Struct)("Built", (parent,), namespace, **options).__name__, leaves.held)


def print_whether_a_refusal_holds_the_metaclass_that_python_hands_over() -> None:
    steps: list[Callable[[], object]] = []

    class ActsWhenAsked:
        def __getattr__(self, name: str) -> object:
            if name == "__mro_entries__" and steps:
                steps.pop()()

            raise AttributeError(name)

    first: Any = type("First", (type(Struct),), {})
    metaclasses = [type("Second", (first, ActsWhenAsked), {})]
    parent = first("Parent", (Struct,), {})
    leaves = LeavesItsMetaclass(parent, weakref.ref(metaclasses[0]), first)
    steps.extend((leaves, lambda: setattr(parent, "__class__", metaclasses.pop())))
    print(refusal_of(type(Struct), (parent, ActsWhenAsked())).split(";")[0], leaves.held)


def print_whether_a_build_holds_a_method_that_its_namespace_drops() -> None:
    namespace: dict[str, object] = {}
    key = ActsWhenCompared("__repr__")
    methods = [new_method() for _ in range(100)]

    def replace_the_method() -> None:
        namespace["__repr__"] = methods.pop()
        gc.collect()
        key.acts.append(replace_the_method)

    class DropsTheMethod(type(Struct)):  # type: ignore[misc]
        def __new__(metatype, name: str, bases: Any, given: Any) -> Any:
            kept = {key: value for key, value in given.items() if key != "__repr__"}

            return type(Struct).__new__(metatype, name, bases, {key: None, **kept})

    parent = type(Struct).__new__(DropsTheMethod, "Parent", (Struct,), {})
    replace_the_method()
    print(repr(type(Struct)("Built", (parent,), namespace)()))


class TextWithoutRepresentation(str):
    def __repr__(self) -> str:
        raise RuntimeError


class ActsWhenCompared:
    def __init__(self, name: str) -> None:
        self.hashed = hash(name)
        self.acts: list[Callable[[], object]] = []

    def __hash__(self) -> int:
        return self.hashed

    def __eq__(self, other: object) -> bool:
        del other

        if self.acts:
            self.acts.pop()()

        return False


class LeavesItsMetaclass:
    def __init__(self, leaving: Any, metaclass: weakref.ref[type], other: type) -> None:
        self.leaving = leaving
        self.metaclass = metaclass
        self.other = other
        self.held: list[bool] = []

    def __call__(self) -> None:
        self.leaving.__class__ = self.other
        gc.collect()
        self.held.append(self.metaclass() is not None)


def metaclass_that_builds(name: str) -> Any:
    def build(metatype: Any, *given: Any) -> Any:
        return type(Struct).__new__(metatype, *given)

    return type(name, (type(Struct),), {"__new__": build})


def new_method() -> Callable[[object], str]:
    def represent(self: object) -> str:
        del self

        return "from the namespace"

    return represent


def refusal_of(metaclass: Any, bases: tuple[object, ...], namespace: Mapping[Any, object] = {}) -> str:
    try:
        return f"accepted {metaclass('Built', bases, dict(namespace))}"
    except (TypeError, ValueError) as refused:
        return f"{type(refused).__name__}: {refused}"
