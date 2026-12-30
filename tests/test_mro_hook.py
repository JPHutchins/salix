import collections.abc
import inspect
import operator
import typing

import pytest

from salix import Struct


class Plain:
    pass


def class_used_in_its_mro(base: type, use: collections.abc.Callable[[type], object]) -> type:
    class Using(type(base)):
        def mro(cls) -> list[type]:
            use(cls)

            return super().mro()

    class Built(base, metaclass=Using):
        x: int
        constant: typing.ClassVar[int] = 3
        body = 4

    return Built


def class_whose_mro_raised(base: type) -> type:
    kept = []

    class Raising(type(base)):
        def mro(cls) -> list[type]:
            kept.append(cls)

            raise RuntimeError("no order")

    with pytest.raises(RuntimeError, match="no order"):

        class Built(base, metaclass=Raising):
            x: int
            body = 4

    return kept[0]


@pytest.mark.parametrize("base", (Plain, Struct))
@pytest.mark.parametrize(
    "name",
    ("note", "body", "__eq__", "__hash__", "__repr__", "__match_args__", "__signature__"),
)
def test_an_attribute_set_in_mro_is_on_the_finished_class(base: type, name: str) -> None:
    value = object()

    assert vars(class_used_in_its_mro(base, lambda cls: setattr(cls, name, value)))[name] is value


def test_a_method_set_in_mro_answers_for_the_instances() -> None:
    def answer(cls: type) -> None:
        cls.__eq__ = lambda self, other: other == "equal"
        cls.__repr__ = lambda self: "set in mro"

    instance = class_used_in_its_mro(Struct, answer)(1)

    assert instance == "equal"
    assert repr(instance) == "set in mro"


@pytest.mark.parametrize("base", (Plain, Struct))
def test_an_attribute_deleted_in_mro_is_gone(base: type) -> None:
    assert not hasattr(class_used_in_its_mro(base, lambda cls: delattr(cls, "body")), "body")


@pytest.mark.parametrize("base", (Plain, Struct))
def test_deleting_a_missing_attribute_in_mro_is_an_attribute_error(base: type) -> None:
    with pytest.raises(AttributeError, match="missing"):
        class_used_in_its_mro(base, lambda cls: delattr(cls, "missing"))


@pytest.mark.parametrize(
    ("name", "refusal"),
    (
        ("x", r"Built\.x does not reach its field's slot"),
        ("constant", r"Built\.constant does not reach its ClassVar's value"),
        ("__new__", r"Built\.__new__ cannot be used on a struct"),
    ),
)
def test_a_name_that_salix_owns_is_refused_when_mro_replaces_it(name: str, refusal: str) -> None:
    with pytest.raises(TypeError, match=refusal):
        class_used_in_its_mro(Struct, lambda cls: setattr(cls, name, object()))


def test_the_signature_is_refused_until_the_class_is_finished() -> None:
    def read(cls: type) -> None:
        with pytest.raises(AttributeError, match="until its class has finished being created"):
            operator.attrgetter("__signature__")(cls)

    assert str(inspect.signature(class_used_in_its_mro(Struct, read))) == "(x: int)"


@pytest.mark.parametrize("base", (Plain, Struct))
def test_a_class_whose_mro_raised_still_takes_attributes(base: type) -> None:
    unfinished = class_whose_mro_raised(base)
    unfinished.note = 1
    del unfinished.body

    assert vars(unfinished)["note"] == 1
    assert "body" not in vars(unfinished)


def test_a_class_whose_mro_raised_has_no_signature() -> None:
    with pytest.raises(AttributeError, match="until its class has finished being created"):
        operator.attrgetter("__signature__")(class_whose_mro_raised(Struct))


MIXIN = Struct.__mro__[1]


@pytest.mark.parametrize(
    "order",
    (
        lambda cls, hooked: [cls, Struct, MIXIN, hooked, object, MIXIN],
        lambda cls, hooked: [cls, Struct, MIXIN, hooked, MIXIN, object],
        lambda cls, hooked: [cls, Struct, object, MIXIN, hooked],
    ),
)
def test_a_hook_that_mro_puts_in_an_odd_place_still_answers_for_copies(
    order: collections.abc.Callable[[type, type], list[type]],
) -> None:
    answered = []

    class Hooked:
        __slots__ = ()

        def __copy__(self) -> object:
            answered.append("copy")
            return self

        def __deepcopy__(self, memo: dict[int, object]) -> object:
            answered.append("deep copy")
            return self

    class Reordered(type(Struct)):
        def mro(cls) -> list[type]:
            return order(cls, Hooked) if Hooked in cls.__bases__ else super().mro()

    class Inner(Struct, Hooked, metaclass=Reordered, frozen=False):
        x: int

    class Outer(Struct):
        held: object = Inner(1)

    instance = Inner(1)
    default = Outer().held
    answered.clear()

    assert Inner.__mro__ == tuple(order(Inner, Hooked))
    assert instance.__copy__() is instance
    assert instance.__deepcopy__({}) is instance
    assert Outer().held is default
    assert answered == ["copy", "deep copy", "deep copy"]


def test_a_default_is_deep_copied_without_the_copy_hook_that_mro_puts_last() -> None:
    class Hooked:
        __slots__ = ()

        def __copy__(self) -> object:
            return "copied"

    class Reordered(type(Struct)):
        def mro(cls) -> list[type]:
            return [cls, Struct, object, MIXIN, Hooked] if Hooked in cls.__bases__ else super().mro()

    class Inner(Struct, Hooked, metaclass=Reordered, frozen=False):
        x: int

    class Outer(Struct):
        held: Inner = Inner(1)

    assert Inner(1).__copy__() == "copied"
    assert Outer().held.x == 1
    assert Outer().held is not Outer().held
