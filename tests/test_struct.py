import gc
import operator
import weakref
from collections.abc import Callable
from dataclasses import dataclass

import pytest

from salix import Struct, set_field


class Point2D(Struct):
    x: float
    y: float


class WithDefaults(Struct):
    a: int
    b: int = 2
    c: int = 3


def test_basic_construct_and_access():
    p = Point2D(1.0, 2.0)
    assert p.x == 1.0
    assert p.y == 2.0
    assert Point2D(x=1.0, y=2.0).x == 1.0
    assert Point2D(1.0, y=2.0).y == 2.0


def test_slots_and_no_dict():
    p = Point2D(1.0, 2.0)
    assert not hasattr(p, "__dict__")
    assert Point2D.__slots__ == ("x", "y")


def test_non_ascii_field_name():
    class MenuItem(Struct):
        café: int

    item = MenuItem(café=3)
    assert item.café == 3
    assert item._struct_fields_ == ("café",)


def test_match_args():
    assert Point2D.__match_args__ == ("x", "y")
    match Point2D(1.0, 2.0):
        case Point2D(x, y):
            assert x == 1.0 and y == 2.0
        case _:
            pytest.fail("pattern did not match")


def test_annotations():
    assert Point2D.__annotations__ == {"x": float, "y": float}


def test_struct_fields_introspection():
    assert Point2D(1.0, 2.0)._struct_fields_ == ("x", "y")
    assert WithDefaults(1)._struct_defaults_ == (2, 3)


def test_introspection_answers_on_the_class_too():
    assert Point2D._struct_fields_ == ("x", "y")
    assert WithDefaults._struct_defaults_ == (2, 3)
    assert Struct._struct_fields_ == ()
    assert Struct._struct_defaults_ == ()


def test_defaults():
    assert WithDefaults(1) == WithDefaults(1, 2, 3)
    assert WithDefaults(1, b=20).b == 20
    assert WithDefaults(1, 0, 0).c == 0


def test_immutable():
    p = Point2D(1.0, 2.0)
    with pytest.raises(AttributeError):
        p.x = 9.0
    with pytest.raises(AttributeError):
        del p.x


def test_eq_compares_instances_of_one_class():
    assert Point2D(1.0, 2.0) == Point2D(1.0, 2.0)
    assert Point2D(1.0, 2.0) != Point2D(1.0, 9.0)

    class Other2D(Struct):
        x: float
        y: float

    assert Point2D(1.0, 2.0) != Other2D(1.0, 2.0)

    class Point1D(Struct):
        x: float

    assert Point1D(1.0) != Point2D(1.0, 2.0)


def test_two_field_less_classes_are_unequal_like_stock_dataclasses():
    @dataclass(frozen=True)
    class StockTop:
        pass

    @dataclass(frozen=True)
    class StockDead:
        pass

    class Top(Struct):
        pass

    class Dead(Struct):
        pass

    assert (StockTop() == StockDead(), Top() == Dead()) == (False, False)
    assert (len({StockTop(), StockDead()}), len({Top(), Dead()})) == (2, 2)
    assert Top() == Top()


def test_a_subclass_instance_is_unequal_to_its_base_s_like_stock_dataclasses():
    @dataclass(frozen=True)
    class StockBase:
        x: int

    @dataclass(frozen=True)
    class StockChild(StockBase):
        pass

    class Base(Struct):
        x: int

    class Child(Base):
        pass

    assert (StockBase(1) == StockChild(1), Base(1) == Child(1)) == (False, False)
    assert (StockChild(1) == StockBase(1), Child(1) == Base(1)) == (False, False)


def test_a_struct_is_unequal_to_a_tuple_of_its_values():
    assert Point2D(1.0, 2.0) != (1.0, 2.0)


class Row(Struct, order=True):
    a: object
    b: object
    c: object
    d: object


def equal_copy_of(value: int) -> int:
    return int(str(value))


@pytest.mark.parametrize("decided_at", range(4))
@pytest.mark.parametrize("same_objects", [(), (0,), (3,), (0, 1), (1, 2), (0, 2), (0, 1, 2, 3)], ids=str)
def test_the_first_field_that_differs_decides_whichever_fields_hold_the_same_object(
    decided_at: int, same_objects: tuple[int, ...]
) -> None:
    values = [10**6 + i for i in range(4)]
    mine = Row(*values)
    twin = Row(*[value if i in same_objects else equal_copy_of(value) for i, value in enumerate(values)])
    greater = Row(
        *[
            getattr(twin, name) if i < decided_at else value + 1 if i == decided_at else 0
            for i, (name, value) in enumerate(zip(Row.__match_args__, values, strict=True))
        ]
    )

    assert (mine == twin, mine != twin, mine < twin, mine <= twin) == (True, False, False, True)
    assert (mine == greater, mine != greater) == (False, True)
    assert (mine < greater, mine <= greater, mine > greater, mine >= greater) == (True, True, False, False)


def test_a_field_that_holds_one_object_on_both_sides_is_equal_without_asking_it() -> None:
    asked = []

    class NeverEqual:
        def __eq__(self, other: object) -> bool:
            asked.append(other)
            return False

        __hash__ = object.__hash__

    value = NeverEqual()
    nan = float("nan")

    assert Row(value, nan, 1, 2) == Row(value, nan, 1, 2)
    assert Row(value, nan, 1, 2) <= Row(value, nan, 1, 2)
    assert asked == []
    assert Row(value, nan, 1, 2) != Row(value, float("nan"), 1, 2)
    assert Row(value, nan, 1, 2) != Row(NeverEqual(), nan, 1, 2)


@pytest.mark.parametrize("compare", [operator.eq, operator.lt], ids=["equality", "ordering"])
def test_a_field_may_drop_both_compared_values_while_it_compares_them(compare: Callable[[object, object], bool]) -> None:
    alive: weakref.WeakSet[object] = weakref.WeakSet()
    alive_while_comparing = []

    class DropsBoth:
        def __init__(self) -> None:
            alive.add(self)

        def __eq__(self, other: object) -> bool:
            for row in (mine, theirs):
                set_field(row, "b", None)

            gc.collect()
            alive_while_comparing.append(len(alive))

            return NotImplemented

        def __lt__(self, other: object) -> bool:
            alive_while_comparing.append(len(alive))

            return True

        __hash__ = object.__hash__

    mine, theirs = Row(1, DropsBoth(), 3, 4), Row(1, DropsBoth(), 3, 4)

    assert compare(mine, theirs) is (compare is operator.lt)
    assert set(alive_while_comparing) == {2}
    assert (mine.b, theirs.b) == (None, None)


def test_repr_names_the_qualified_class_like_stock_dataclasses():
    def define():
        @dataclass
        class StockPoint:
            x: int

        class Point(Struct):
            x: int

        return StockPoint, Point

    StockPoint, Point = define()

    assert repr(Point(1)) == repr(StockPoint(1)).replace("StockPoint", "Point")

    StockPoint.__qualname__ = "Renamed"
    Point.__qualname__ = "Renamed"

    assert repr(Point(1)) == repr(StockPoint(1)) == "Renamed(x=1)"


def test_hash():
    assert hash(Point2D(1.0, 2.0)) == hash(Point2D(1.0, 2.0))
    assert hash(Point2D(1.0, 2.0)) == hash((1.0, 2.0))
    assert len({Point2D(1.0, 2.0), Point2D(1.0, 2.0)}) == 1


def test_repr():
    assert repr(Point2D(1.0, 2.0)) == "Point2D(x=1.0, y=2.0)"
    assert repr(WithDefaults(1)) == "WithDefaults(a=1, b=2, c=3)"


@pytest.mark.parametrize("width", [0, 1, 40])
@pytest.mark.parametrize("value", [1, "x" * 1000, "\u00e9", "\u6f22" * 40, "\U0001f600"], ids=ascii)
def test_repr_joins_the_field_reprs_at_any_length_and_width(width: int, value: object) -> None:
    names = [f"field_{i}" for i in range(width)]
    wide = type(Struct)("W\u00efde", (Struct,), {"__annotations__": dict.fromkeys(names, object)})

    assert repr(wide(*[value] * width)) == f"W\u00efde({', '.join(f'{name}={value!r}' for name in names)})"


@pytest.mark.parametrize("bad", [
    lambda: Point2D(1.0),
    lambda: Point2D(1.0, 2.0, 3.0),
    lambda: Point2D(1.0, 2.0, z=3.0),
    lambda: Point2D(1.0, x=2.0),
])
def test_errors(bad):
    with pytest.raises(TypeError):
        bad()


def test_inheritance_extends_fields():
    class Point3D(Point2D):
        z: float

    p = Point3D(1.0, 2.0, 3.0)
    assert (p.x, p.y, p.z) == (1.0, 2.0, 3.0)
    assert Point3D.__match_args__ == ("x", "y", "z")
    assert p._struct_fields_ == ("x", "y", "z")


def test_empty_struct():
    class Empty(Struct):
        pass

    assert Empty() == Empty()
    assert repr(Empty()) == f"{Empty.__qualname__}()"


def test_metaclass_identity():
    assert type(Point2D) is type(Struct)
    assert isinstance(Point2D(1.0, 2.0), Struct)


def test_module_of_the_exported_names():
    assert Struct.__module__ == "salix"
    assert Point2D.__module__ == __name__
