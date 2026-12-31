import gc
import operator
import sys
from collections.abc import Callable
from dataclasses import InitVar
from weakref import ref

import pytest
from platforms import (
    WITHOUT_CORE_DUMPS,
    printed_by_a_fresh_interpreter,
    starts_a_subprocess,
)

import salix
from salix import Struct


class Successor(Struct, frozen=False, order=True):
    first: object
    second: object


class Reordered(Struct, frozen=False, order=True):
    second: object
    first: object


every_successor = pytest.mark.parametrize("successor", (Successor, Reordered))


class Abandonment:
    def __init__(self, successor: type[Struct]) -> None:
        self.successor = successor
        self.abandoned: Callable[[], type[Struct] | None] = lambda: None
        self.lived_on: list[bool] = []

    def __call__(self) -> None:
        if self.abandoned() is not None:
            for instance in self.instances():
                instance.__class__ = self.successor
            gc.collect()
            self.lived_on.append(self.abandoned() is not None)

    def instances(self) -> tuple[Struct, ...]:
        return tuple(found for found in gc.get_objects() if type(found) is self.abandoned())

    def expect(self, instance: Struct) -> None:
        self.abandoned = ref(type(instance))

    def left_the_class_alive(self) -> bool:
        gc.collect()
        return self.lived_on != [] and all(self.lived_on) and self.abandoned() is None

    def freed_the_class(self) -> bool:
        return self.lived_on == [False]


class AbandonsItsClass:  # noqa: PLW1641
    def __init__(self, abandon: Abandonment) -> None:
        self.abandon = abandon

    def __eq__(self, other: object) -> bool:
        self.abandon()
        return True

    def __repr__(self) -> str:
        self.abandon()
        return "abandoned"

    def __str__(self) -> str:
        self.abandon()
        return "abandoned"

    def __deepcopy__(self, memo: dict[int, object]) -> "AbandonsItsClass":
        self.abandon()
        return self


class AbandonsItsClassOnceReleased(AbandonsItsClass):  # noqa: PLW1641
    def __eq__(self, other: object) -> bool:
        for instance in self.abandon.instances():
            salix.set_field(instance, "first", None)
        return True

    def __del__(self) -> None:
        self.abandon()


class AbandoningName(str):
    abandon: Abandonment

    def __str__(self) -> str:
        self.abandon()
        return "abandoned"

    def __eq__(self, other: object) -> bool:
        self.abandon()
        return str.__eq__(self, other)

    __hash__ = str.__hash__


every_abandoning_value = pytest.mark.parametrize(
    "abandoning", (AbandonsItsClass, AbandonsItsClassOnceReleased)
)


def raises_that_the_class_changed() -> pytest.RaisesExc[RuntimeError]:
    return pytest.raises(RuntimeError, match="the class of a struct changed while it was read")


@every_successor
@every_abandoning_value
@pytest.mark.parametrize("compare", (operator.eq, operator.ne, operator.lt, operator.ge))
def test_a_comparison_refuses_to_go_on_when_an_eq_abandons_the_class(
    successor: type[Struct],
    abandoning: type[AbandonsItsClass],
    compare: Callable[[object, object], bool],
) -> None:
    abandon = Abandonment(successor)

    def pair() -> tuple[Struct, Struct]:
        class Current(Struct, frozen=False, order=True):
            first: object
            second: object

        return Current(abandoning(abandon), 1), Current(abandoning(abandon), 2)

    mine, theirs = pair()
    abandon.expect(mine)

    with raises_that_the_class_changed():
        compare(mine, theirs)

    assert type(mine) is type(theirs) is successor
    assert abandon.freed_the_class()


@every_successor
def test_repr_refuses_to_go_on_when_a_field_abandons_the_class(successor: type[Struct]) -> None:
    abandon = Abandonment(successor)

    def current() -> Struct:
        class Current(Struct, frozen=False):
            first: object
            second: object

        return Current(AbandonsItsClass(abandon), 2)

    instance = current()
    abandon.expect(instance)

    with raises_that_the_class_changed():
        repr(instance)

    assert abandon.freed_the_class()


@pytest.mark.skipif(sys.version_info < (3, 14), reason="repr calls a name's __str__ from 3.14")
@every_successor
def test_repr_refuses_to_go_on_when_the_name_of_the_class_abandons_it(
    successor: type[Struct],
) -> None:
    abandon = Abandonment(successor)
    name = AbandoningName("Current")
    name.abandon = abandon

    def current() -> Struct:
        class Current(Struct, frozen=False):
            first: object
            second: object

        Current.__qualname__ = name

        return Current(1, 2)

    instance = current()
    abandon.expect(instance)

    with raises_that_the_class_changed():
        repr(instance)

    assert abandon.freed_the_class()


@every_successor
def test_replace_keeps_the_class_that_post_init_abandons(successor: type[Struct]) -> None:
    abandon = Abandonment(successor)

    def abandon_after_init(self: Struct) -> None:
        abandon()

    def current() -> Struct:
        class Current(Struct, frozen=False):
            first: object
            second: object
            __post_init__ = abandon_after_init

        return Current(1, 2)

    instance = current()
    abandon.expect(instance)
    replaced = instance.__replace__(second=3)

    assert salix.to_dict(replaced) == {"first": 1, "second": 3}
    del replaced
    assert abandon.left_the_class_alive()


def test_replace_keeps_the_class_that_the_default_of_an_init_var_abandons() -> None:
    abandon = Abandonment(Successor)

    def current() -> Struct:
        class Current(Struct, frozen=False):
            first: object
            second: object
            extra: InitVar[object] = [AbandonsItsClass(abandon)]  # noqa: RUF012

        return Current(1, 2)

    instance = current()
    abandon.expect(instance)
    replaced = instance.__replace__(second=3)

    assert salix.to_dict(replaced) == {"first": 1, "second": 3}
    del replaced
    assert abandon.left_the_class_alive()


def test_replace_keeps_the_class_that_an_init_abandons() -> None:
    abandon = Abandonment(Successor)

    def initialize_and_abandon(self: Struct, first: object, second: object) -> None:
        salix.set_field(self, "first", first)
        salix.set_field(self, "second", second)
        abandon()

    def current() -> Struct:
        class Current(Struct, frozen=False):
            first: object
            second: object
            __init__ = initialize_and_abandon

        return Current(1, 2)

    instance = current()
    abandon.expect(instance)
    with pytest.raises(TypeError, match="is not safe"):
        instance.__replace__(second=3)

    assert abandon.left_the_class_alive()


def test_replace_keeps_the_class_that_a_name_abandons() -> None:
    abandon = Abandonment(Successor)

    def initialize(self: Struct, first: object, second: object) -> None:
        salix.set_field(self, "first", first)
        salix.set_field(self, "second", second)

    def current() -> Struct:
        class Current(Struct, frozen=False):
            first: object
            second: object
            __init__ = initialize

        return Current(1, 2)

    instance = current()
    abandon.expect(instance)
    name = AbandoningName("second")
    name.abandon = abandon
    replaced = instance.__replace__(**{name: 3})

    assert salix.to_dict(replaced) == {"first": 1, "second": 3}
    del replaced
    assert abandon.left_the_class_alive()


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")
def test_replace_keeps_the_class_that_the_message_of_a_group_abandons() -> None:
    from builtins import ExceptionGroup

    class Later(ExceptionGroup, Struct, frozen=False):
        message: object
        exceptions: list[Exception]

    abandon = Abandonment(Later)

    def current() -> Struct:
        class Current(ExceptionGroup, Struct, frozen=False):
            message: object
            exceptions: list[Exception]

        return Current("group", [ValueError()])

    instance = current()
    abandon.expect(instance)
    replaced = instance.__replace__(
        message=AbandonsItsClass(abandon), exceptions=[KeyError()]
    )

    assert str(replaced).startswith("abandoned")
    del replaced
    assert abandon.left_the_class_alive()


def test_an_init_refuses_to_go_on_when_a_default_abandons_the_class() -> None:
    abandon = Abandonment(Successor)
    built: list[Struct] = []

    class Base(Struct, frozen=False):
        first: object
        second: object

        def __new__(cls, *arguments: object) -> Struct:
            return built.pop() if built else super().__new__(cls)

        def __init__(self) -> None:
            pass

    class Later(Base, frozen=False):
        pass

    def unfilled() -> Struct:
        class Current(Base, frozen=False):
            first: object = [AbandonsItsClass(abandon)]
            second: object = 2

        return Current.__new__(Current)

    abandon.successor = Later
    built.append(unfilled())
    abandon.expect(built[0])

    with raises_that_the_class_changed():
        Base()

    assert abandon.freed_the_class()


def test_a_default_outlives_the_class_that_its_refused_copy_abandons() -> None:
    abandon = Abandonment(Successor)
    built: list[Struct] = []
    released: list[int] = []

    class RefusesToBeCopied:
        def __deepcopy__(self, memo: dict[int, object]) -> object:
            abandon()
            raise TypeError("refused")

    class Default(list[object]):
        def __del__(self) -> None:
            released.append(len(self))

    class Base(Struct, frozen=False):
        first: object
        second: object

        def __new__(cls, *arguments: object) -> Struct:
            return built.pop() if built else super().__new__(cls)

        def __init__(self) -> None:
            pass

    class Later(Base, frozen=False):
        pass

    def unfilled() -> Struct:
        class Current(Base, frozen=False):
            first: object = Default([RefusesToBeCopied()])
            second: object = 2

        return Current.__new__(Current)

    abandon.successor = Later
    built.append(unfilled())
    abandon.expect(built[0])

    with raises_that_the_class_changed():
        Base()

    assert abandon.freed_the_class()
    assert released.count(1) == 1


def test_a_new_that_returns_a_subclass_gets_its_defaults() -> None:
    class Base(Exception, Struct, frozen=False):
        code: int = 3

        def __new__(cls, *arguments: object) -> Exception:
            return Exception.__new__(Derived, *arguments)

    class Derived(Base, frozen=False):
        pass

    built = Base()

    assert type(built) is Derived
    assert built.code == 3


@starts_a_subprocess
@pytest.mark.parametrize("kind", ["bytearray", "list", "dict", "set"])
def test_the_class_of_an_empty_default_outlives_its_copy(kind: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
import gc
import weakref
from salix import Struct

instances = []
lived_on = []

class Later({kind}, Struct, frozen=False):
    pass

class Now({kind}, Struct, frozen=False):
    __hash__ = None

    def __init__(self, *values):
        instances.append(self)

        if abandoned() is not None:
            for instance in instances:
                instance.__class__ = Later

            gc.collect()
            lived_on.append(abandoned() is not None)

abandoned = lambda: None
default = Now()
abandoned = weakref.ref(Now)
del Now

type(Struct)("Outer", (Struct,), {{"__annotations__": {{"field": {kind}}}, "field": default}})
gc.collect()
print(lived_on, abandoned() is None)
""", debugs_memory=True) == "[True] True"
