import copy
import gc
import pickle
import sys
import sysconfig
import weakref
from collections.abc import Callable
from functools import cached_property
from operator import attrgetter
from types import new_class
from typing import ClassVar, Generic, TypeVar, get_args, get_origin, get_type_hints

import pytest

from salix import Getter, Struct, field, getter, set_field

T = TypeVar("T")


class Node(Struct):
    name: str
    size: int = 0


class Leaf(Node):
    color: str = "green"


class Redeclared(Node):
    name: str
    extra: int = 0


class Keyword(Struct):
    first: int
    named: int = field(kw_only=True, default=5)


class Box(Struct, Generic[T]):
    value: T


class Refusal(Struct, Exception):
    code: int


class Other(Struct):
    name: str


class Slotted:
    __slots__ = ("extra",)


class OverSlotted(Struct, Slotted):
    name: str


class OwnValue(Struct, StopIteration):
    value: int

    def __init__(self, value: int) -> None:
        set_field(self, "value", value)


@pytest.mark.parametrize(
    ("owner", "name", "item"),
    [
        (Node, "name", Node("a", 1)),
        (Node, "size", Node("a")),
        (Leaf, "name", Leaf("a")),
        (Leaf, "color", Leaf("a")),
        (Redeclared, "name", Redeclared("a")),
        (Redeclared, "extra", Redeclared("a", 1, 2)),
        (Keyword, "named", Keyword(1)),
        (Keyword, "named", Keyword(1, named=2)),
        (Box, "value", Box([1])),
        (Refusal, "code", Refusal(7)),
        (OverSlotted, "name", OverSlotted("a")),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_a_getter_reads_what_the_attribute_reads(owner, name, item):
    assert getter(owner, getattr(owner, name))(item) is getattr(item, name)


def test_a_field_that_shares_the_name_of_a_built_in_member_reads_the_field():
    refusal = OwnValue(3)
    set_field(refusal, "value", 4)

    assert getter(OwnValue, OwnValue.value)(refusal) == 4


def test_a_getter_of_a_base_reads_an_instance_of_a_subclass():
    assert getter(Node, Node.name)(Leaf("a")) == "a"


def test_a_field_named_through_the_base_belongs_to_the_subclass():
    assert getter(Leaf, Node.name)(Leaf("a")) == "a"


@pytest.mark.parametrize(
    ("owner", "refusal"),
    [
        (3, "getter() expects a struct class, not an instance of int"),
        (int, "getter() expects a struct class, not the class int"),
        (Slotted, "getter() expects a struct class, not the class Slotted"),
        (Node("a"), "getter() expects a struct class, not an instance of Node"),
        (Box[int], "getter() expects a struct class, not an instance of _GenericAlias"),
    ],
)
def test_an_owner_that_is_not_a_struct_class_is_refused(owner, refusal):
    with pytest.raises(TypeError) as refused:
        getter(owner, Node.name)

    assert str(refused.value) == refusal


@pytest.mark.parametrize(
    ("owner", "value", "refusal"),
    [
        (Node, 3, "getter() expects a field of 'Node', not int"),
        (Node, "name", "getter() expects a field of 'Node', not str"),
        (Node, Other.name, "getter() expects a field of 'Node', not <member 'name' of 'Other' objects>"),
        (Node, Leaf.color, "getter() expects a field of 'Node', not <member 'color' of 'Leaf' objects>"),
        (Struct, Node.name, "getter() expects a field of 'Struct', not <member 'name' of 'Node' objects>"),
        (OverSlotted, Slotted.extra, "getter() expects a field of 'OverSlotted', not <member 'extra' of 'Slotted' objects>"),
        (OwnValue, StopIteration.value, "getter() expects a field of 'OwnValue', not <member 'value' of 'StopIteration' objects>"),
    ],
)
def test_a_value_that_is_not_a_field_of_the_owner_is_refused(owner, value, refusal):
    with pytest.raises(TypeError) as refused:
        getter(owner, value)

    assert str(refused.value) == refusal


class Wide(Struct):
    first: int
    second: int
    name: str


class Integral(Struct, UnicodeDecodeError):
    start: int

    def __init__(self, start: int) -> None:
        set_field(self, "start", start)


@pytest.mark.parametrize(
    ("base", "name", "rebound"),
    [
        (Node, "name", Wide.name),
        (Node, "name", Other.name),
        (Integral, "start", UnicodeDecodeError.start),
    ],
    ids=["at another offset", "of an unrelated struct", "of a built-in base"],
)
def test_a_name_rebound_to_a_member_that_is_not_the_field_is_refused(base, name, rebound):
    class Plain:
        pass

    class Derived(Plain, base):
        pass

    setattr(Plain, name, rebound)

    assert getattr(Derived, name) is rebound

    with pytest.raises(TypeError, match=r"getter\(\) expects a field of 'Derived', not <member"):
        getter(Derived, rebound)


def test_a_name_rebound_to_the_field_itself_is_accepted():
    class Plain:
        pass

    class Derived(Plain, Node):
        pass

    Plain.name = Node.name

    assert getter(Derived, Derived.name)(Derived("a")) == "a"


def test_a_field_that_the_owner_no_longer_names_is_refused():
    class Plain:
        pass

    class Derived(Plain, Node):
        pass

    Plain.name = "rebound"

    assert Derived("a").name == "rebound"

    with pytest.raises(TypeError, match=r"getter\(\) expects a field of 'Derived', not <member"):
        getter(Derived, Node.name)


def test_an_owner_whose_creation_has_not_finished_is_refused():
    refusals = []

    class Announcing:
        def __set_name__(self, owner, name):
            try:
                getter(owner, Node.name)
            except TypeError as error:
                refusals.append(str(error))

    class Unfinished(Struct):
        value: int
        announced = Announcing()

    assert refusals == ["cannot read the fields of 'Unfinished' until its class has finished being created"]


@pytest.mark.parametrize("item", [Other("a"), Node, 3, None], ids=repr)
def test_an_item_of_the_wrong_type_is_refused(item):
    with pytest.raises(TypeError, match=r"the getter of field 'name' of 'Node' does not apply to a '.*' object"):
        getter(Node, Node.name)(item)


def test_the_getter_of_a_subclass_refuses_an_instance_of_its_base():
    with pytest.raises(TypeError, match="the getter of field 'name' of 'Leaf' does not apply to a 'Node' object"):
        getter(Leaf, Leaf.name)(Node("a"))


def test_an_unset_field_raises_what_the_attribute_raises():
    unset = Node.__new__(Node)

    with pytest.raises(AttributeError) as by_attribute:
        unset.name  # noqa: B018

    with pytest.raises(AttributeError) as by_getter:
        getter(Node, Node.name)(unset)

    assert str(by_getter.value) == str(by_attribute.value)


@pytest.mark.parametrize("count", [0, 1, 3])
def test_getter_takes_two_arguments(count):
    with pytest.raises(TypeError, match=rf"getter\(\) takes exactly 2 arguments \({count} given\)"):
        getter(*(Node, Node.name, 3)[:count])


def test_a_getter_takes_one_positional_argument():
    name = getter(Node, Node.name)

    with pytest.raises(TypeError, match=r"a getter takes exactly one argument \(0 given\)"):
        name()

    with pytest.raises(TypeError, match=r"a getter takes exactly one argument \(2 given\)"):
        name(Node("a"), Node("b"))

    with pytest.raises(TypeError, match="a getter takes no keyword arguments"):
        name(item=Node("a"))

    with pytest.raises(TypeError, match="a getter takes no keyword arguments"):
        name(Node("a"), item=Node("a"))

    assert name(*[Node("a")], **{}) == "a"


def test_a_getter_sorts():
    nodes = [Node("c", 1), Node("a", 3), Node("b", 2)]

    assert sorted(nodes, key=getter(Node, Node.size)) == sorted(nodes, key=attrgetter("size"))


def test_a_getter_in_a_class_body_does_not_bind():
    class Holder:
        read = getter(Node, Node.name)

    assert Holder().read(Node("a")) == "a"


def test_only_getter_makes_a_getter():
    made = type(getter(Node, Node.name))

    with pytest.raises(TypeError):
        made()

    with pytest.raises(TypeError):
        object.__new__(made)

    with pytest.raises(TypeError):
        type("Derived", (made,), {})


def test_the_type_of_a_getter_is_public() -> None:
    assert type(getter(Node, Node.name)) is Getter
    assert isinstance(getter(Node, Node.name), Getter)
    assert not isinstance(attrgetter("name"), Getter)


def test_the_type_keeps_its_own_names() -> None:
    assert (Getter.__module__, Getter.__name__, Getter.__qualname__) == ("salix", "Getter", "Getter")
    assert pickle.loads(pickle.dumps(Getter)) is Getter


def test_the_type_takes_the_owner_and_the_value() -> None:
    assert get_origin(Getter[Node, str]) is Getter
    assert get_args(Getter[Node, str]) == (Node, str)
    assert Getter[Node, T][str] == Getter[Node, str]


def test_a_subscripted_getter_makes_no_getter() -> None:
    with pytest.raises(TypeError):
        Getter[Node, str](Node, Node.name)

    with pytest.raises(TypeError):
        new_class("Derived", (Getter[Node, str],))


class Table(Struct):
    key: Getter[Node, str] = getter(Node, Node.name)
    size: ClassVar[Getter[Node, int]] = getter(Node, Node.size)


def test_a_struct_holds_a_getter_in_a_field_and_in_a_class_variable() -> None:
    assert Table._struct_fields_ == ("key",)
    assert Table().key(Node("a", 1)) == "a"
    assert Table().size(Node("a", 1)) == 1
    assert get_type_hints(Table) == {"key": Getter[Node, str], "size": ClassVar[Getter[Node, int]]}


@pytest.mark.parametrize("protocol", range(pickle.HIGHEST_PROTOCOL + 1))
def test_a_getter_cannot_be_pickled(protocol):
    with pytest.raises(TypeError, match="cannot pickle"):
        pickle.dumps(getter(Node, Node.name), protocol)


@pytest.mark.parametrize("copied", [copy.copy, copy.deepcopy])
def test_a_copy_of_a_getter_is_the_getter(copied: Callable[[object], object]) -> None:
    name = getter(Node, Node.name)

    assert copied(name) is name


def test_a_deep_copy_keeps_the_getters_inside_it() -> None:
    class Writable(Struct, frozen=False):
        key: object

    name = getter(Node, Node.name)
    writable = Writable(name)

    assert copy.deepcopy([name])[0] is name
    assert copy.deepcopy(writable) is not writable
    assert copy.deepcopy(writable).key is name


def test_a_getter_names_its_module() -> None:
    name = getter(Node, Node.name)

    assert name.__module__ == "salix"

    with pytest.raises(AttributeError):
        name.__module__ = "elsewhere"


def test_a_getter_computes_a_cached_property() -> None:
    class Unslotted:
        pass

    class Named(Struct, Unslotted):
        name: list[str]

    class Cached(Named):
        first = cached_property(getter(Named, Named.name))

    cached = Cached(["a"])

    assert cached.first is cached.name
    assert vars(cached) == {"first": ["a"]}


@pytest.mark.parametrize("through", ["owner", "field"])
def test_a_class_in_a_cycle_with_its_own_getter_is_collected(through):
    class Base(Struct):
        name: str

    class Derived(Base):
        pass

    if through == "owner":
        Derived.read = getter(Derived, Base.name)
    else:
        Base.read = getter(Base, Base.name)

    watched = weakref.ref(Derived if through == "owner" else Base)
    del Base, Derived
    gc.collect()

    assert watched() is None


def test_a_getter_keeps_the_class_it_reads():
    def made():
        class Local(Struct):
            name: str

        return getter(Local, Local.name), Local("a")

    read, item = made()
    gc.collect()

    assert read(item) == "a"


@pytest.mark.skipif(
    bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
    reason="getrefcount is not a reliable probe without the GIL",
)
def test_a_getter_releases_what_it_took():
    class Local(Struct):
        name: object

    value = object()
    item = Local(value)
    unset = Local.__new__(Local)
    declared = Local.name
    watched = (Local, declared, value, item, unset)

    def rounds():
        read = copy.deepcopy(copy.copy(getter(Local, declared)))

        for wrong in (unset, 3):
            with pytest.raises((AttributeError, TypeError)):
                read(wrong)

        with pytest.raises(TypeError):
            getter(Local, Node.name)

        return read(item) is value

    assert rounds()
    gc.collect()
    before = [sys.getrefcount(each) for each in watched]
    assert all(rounds() for _ in range(100))
    gc.collect()

    assert [sys.getrefcount(each) for each in watched] == before
