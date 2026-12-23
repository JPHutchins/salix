from collections.abc import Callable, Iterator
from dataclasses import KW_ONLY, InitVar
from functools import cached_property, partial
from typing import Any, ClassVar, Generic, Literal, Protocol, TypeVar

from typing_extensions import assert_type

from salix import (
    MISSING,
    Field,
    FrozenInstanceError,
    Getter,
    Struct,
    count_by,
    field,
    fields,
    flat_tuple,
    from_mapping,
    getter,
    group_by,
    preorder,
    reachable,
    replace,
    set_field,
    to_dict,
)


class Point(Struct):
    x: int
    y: str


class Defaulted(Struct):
    a: int
    b: str = "b"


class Constants(Struct):
    limit: ClassVar[int] = 10
    name: str


class Mutable(Struct, frozen=False):
    value: int


class Seeded(Struct):
    a: int
    seed: InitVar[int]

    def __post_init__(self, seed: int) -> None:
        pass


class SeededByDefault(Struct):
    a: int
    seed: InitVar[int] = 0

    def __post_init__(self, seed: int) -> None:
        pass


T = TypeVar("T")


class Ok(Struct, Generic[T]):
    value: T


class OkInteger(Ok[int]):
    pass


class Tree(Struct):
    name: str
    children: "tuple[Tree, ...]" = ()
    size: int = field(kw_only=True, default=0)


class Colored(Tree):
    color: str = "green"


class Step(Struct, eq=False):
    following: "tuple[Step, ...]" = ()


class WritableStep(Struct, eq=False, frozen=False):
    following: "tuple[WritableStep, ...]" = ()


class NamedStep(WritableStep, frozen=False):
    others: "tuple[NamedStep, ...]" = ()


class HasNeeds(Protocol):
    @property
    def needs(self) -> "tuple[HasNeeds, ...]": ...


class Explicit(Struct, frozen=True):
    value: int


class Ordered(Struct, order=True):
    rank: int


class Options(Struct, eq=True, repr=False, match_args=False, weakref=True):
    value: int


class KeywordOnly(Struct, kw_only=True):
    x: int
    y: str = "y"


class AfterTheMarker(Struct):
    x: int = 1
    _: KW_ONLY
    y: int


class OneKeywordOnlyField(Struct):
    x: int = 1
    y: int = field(kw_only=True)
    z: str = field(default="z")


def the_constructor_is_synthesised_from_the_annotations() -> None:
    assert_type(Point(1, "two").x, int)
    assert_type(Point(1, "two").y, str)
    assert_type(Point(x=1, y="two").x, int)


def a_default_makes_its_argument_optional() -> None:
    assert_type(Defaulted(1).b, str)
    assert_type(Defaulted(1, "other").b, str)


def a_class_var_is_a_class_attribute_and_not_a_constructor_argument() -> None:
    assert_type(Constants.limit, int)
    assert_type(Constants("x").limit, int)
    assert_type(Constants("x").name, str)


def an_init_var_is_a_constructor_argument_and_not_a_field() -> None:
    assert_type(Seeded(1, 2).a, int)
    assert_type(Seeded(a=1, seed=2), Seeded)


def a_keyword_only_field_is_passed_by_name() -> None:
    assert_type(KeywordOnly(x=1).y, str)
    assert_type(AfterTheMarker(2, y=3).y, int)
    assert_type(OneKeywordOnlyField(y=2).z, str)
    assert_type(OneKeywordOnlyField(3, "w", y=2), OneKeywordOnlyField)


def a_mutable_struct_accepts_a_write() -> None:
    instance = Mutable(1)
    instance.value = 2


def inheritance_extends_the_signature() -> None:
    class Point3D(Point):
        z: float

    assert_type(Point3D(1, "two", 3.0).z, float)


def introspection_is_typed_on_both_the_class_and_the_instance() -> None:
    assert_type(Point._struct_fields_, tuple[str, ...])
    assert_type(Point(1, "two")._struct_fields_, tuple[str, ...])
    assert_type(Point.__struct_fields__, tuple[str, ...])
    assert_type(Point(1, "two").__struct_fields__, tuple[str, ...])
    assert_type(Point._struct_annotations_, tuple[Any, ...])
    assert_type(Point.__struct_annotations__, tuple[Any, ...])
    assert_type(Point._struct_metadata_, tuple[tuple[Any, ...], ...])
    assert_type(Point.__struct_metadata__, tuple[tuple[Any, ...], ...])
    assert_type(Point.__match_args__, tuple[Literal["x"], Literal["y"]])


def a_struct_is_a_struct() -> None:
    def take(struct: Struct) -> Struct:
        return struct

    take(Point(1, "two"))
    take(Explicit(1))


def order_synthesises_the_comparisons() -> None:
    assert_type(Ordered(1) < Ordered(2), bool)
    assert_type(Ordered(1) <= Ordered(2), bool)
    assert_type(Ordered(1) > Ordered(2), bool)
    assert_type(Ordered(1) >= Ordered(2), bool)
    assert_type(sorted([Ordered(1), Ordered(2)]), list[Ordered])


def the_options_a_checker_cannot_see_are_still_accepted() -> None:
    """eq, repr, match_args and weakref have no type-level meaning; declaring
    them on __init_subclass__ is what keeps the class definition from erroring.
    """

    assert_type(Options(1).value, int)


def a_struct_hierarchy_declares_its_own_class_keyword() -> None:
    class Base(Struct):
        def __init_subclass__(
            cls, plugin: str | None = None, **keywords: Any
        ) -> None:
            super().__init_subclass__(**keywords)

    class Child(Base, plugin="x"):
        value: int

    assert_type(Child(1).value, int)


def set_field_takes_a_struct_a_name_and_any_value() -> None:
    assert_type(set_field(Point(1, "two"), "x", 9), None)
    set_field(Point(1, "two"), "y", object())


def subscripting_a_generic_struct_narrows_the_field_type() -> None:
    assert_type(Ok(3).value, int)
    assert_type(Ok[str]("x").value, str)


def replace_returns_the_concrete_struct_type() -> None:
    assert_type(replace(Point(1, "two"), x=9), Point)


def replace_takes_an_init_var_and_may_omit_one_with_a_default() -> None:
    assert_type(replace(Seeded(1, 2), a=3, seed=4), Seeded)
    assert_type(replace(SeededByDefault(1), a=3), SeededByDefault)


def from_mapping_returns_the_concrete_struct_type() -> None:
    assert_type(from_mapping(Point, {"x": 1, "y": "two"}), Point)
    from_mapping(Point, {"x": object()})


def to_dict_maps_field_names_to_values() -> None:
    assert_type(to_dict(Point(1, "two")), dict[str, object])


def fields_reads_records_from_a_class_or_an_instance() -> None:
    assert_type(fields(Point), tuple[Field, ...])
    assert_type(fields(Point(1, "two")), tuple[Field, ...])
    assert_type(fields(Point)[0].name, str)
    assert_type(fields(Point)[0].annotated_metadata, tuple[Any, ...])
    assert_type(fields(Point)[0].__replace__(name="renamed"), Field)
    assert_type(fields(Point)[0].default is MISSING, bool)


def a_getter_has_the_types_of_the_owner_and_the_field() -> None:
    assert_type(getter(Tree, Tree.name), Getter[Tree, str])
    assert_type(getter(Tree, Tree.children), Getter[Tree, tuple[Tree, ...]])
    assert_type(getter(Tree, Tree.size), Getter[Tree, int])
    assert_type(getter(Colored, Colored.name), Getter[Colored, str])
    assert_type(getter(Colored, Tree.name), Getter[Colored, str])
    assert_type(getter(OkInteger, OkInteger.value), Getter[OkInteger, int])


def a_getter_is_a_sort_key() -> None:
    assert_type(sorted([Tree("a")], key=getter(Tree, Tree.name)), list[Tree])
    assert_type(max([Tree("a")], key=getter(Tree, Tree.size)), Tree)


class ByName:
    inferred = getter(Tree, Tree.name)
    declared: Getter[Tree, str] = getter(Tree, Tree.name)
    constant: ClassVar[Getter[Tree, str]] = getter(Tree, Tree.name)


class Column(Struct):
    key: Getter[Tree, str] = getter(Tree, Tree.name)


def a_getter_is_called_through_a_class_attribute(tree: Tree) -> None:
    assert_type(ByName.inferred(tree), str)
    assert_type(ByName().inferred(tree), str)
    assert_type(ByName().declared(tree), str)
    assert_type(ByName().constant(tree), str)
    assert_type(Column().key(tree), str)
    assert_type(sorted([tree], key=ByName().inferred), list[Tree])
    assert_type(sorted([tree], key=ByName().constant), list[Tree])


def a_getter_reads_a_subclass_and_returns_a_wider_type(name_of: Getter[Tree, str]) -> Getter[Colored, object]:
    return name_of


def a_getter_stands_in_for_a_function(tree: Tree, replaced: bool) -> None:
    def shout(tree: Tree) -> str:
        return tree.name.upper()

    def read(functions: list[Callable[[Tree], str]]) -> list[str]:
        return [function(tree) for function in functions]

    def look_up(functions: dict[str, Callable[[Tree], str]]) -> str:
        return functions["name"](tree)

    function: Callable[[Tree], str] = getter(Tree, Tree.name)
    either = getter(Tree, Tree.name)
    listed = [getter(Tree, Tree.name)]
    named = {"name": getter(Tree, Tree.name)}

    if replaced:
        either = shout

    listed.append(shout)
    named["shout"] = shout

    assert_type(function(tree), str)
    assert_type(either(tree), str)
    assert_type(read(listed), list[str])
    assert_type(look_up(named), str)


def a_getter_computes_a_cached_property() -> None:
    class Cached:
        name = cached_property(getter(Tree, Tree.name))

    assert_type(Cached().name, str)


def flat_tuple_joins_what_the_function_returns() -> None:
    def descendants(tree: Tree) -> Iterator[Tree]:
        yield from tree.children

    assert_type(flat_tuple(getter(Tree, Tree.children), [Tree("a")]), tuple[Tree, ...])
    assert_type(flat_tuple(descendants, (Tree("a"),)), tuple[Tree, ...])
    assert_type(flat_tuple(lambda tree: tree.children, [Tree("a")]), tuple[Tree, ...])
    assert_type(flat_tuple(str.split, ["a b"]), tuple[str, ...])
    assert_type(partial(flat_tuple, getter(Tree, Tree.children))([Tree("a")]), tuple[Tree, ...])


def flat_tuple_takes_items_of_a_subclass() -> None:
    children_of = getter(Tree, Tree.children)

    assert_type(flat_tuple(children_of, [Colored("a")]), tuple[Tree, ...])
    assert_type(flat_tuple(getter(Colored, Colored.children), [Colored("a")]), tuple[Tree, ...])


def reachable_collects_the_type_of_the_roots(calls: dict[str, tuple[str, ...]], colored: list[Colored]) -> None:
    def children(tree: Tree) -> Iterator[Tree]:
        yield from tree.children

    children_of = getter(Tree, Tree.children)
    of_a_subclass: frozenset[Tree] = reachable(children_of, colored)

    assert_type(of_a_subclass, frozenset[Tree])
    assert_type(reachable(calls.__getitem__, ("main",)), frozenset[str])
    assert_type(reachable(lambda name: calls.get(name, ()), {"main"}), frozenset[str])
    assert_type(reachable(getter(Tree, Tree.children), [Tree("a")]), frozenset[Tree])
    assert_type(reachable(children_of, (Tree("a"),)), frozenset[Tree])
    assert_type(reachable(children, (Tree("a"),)), frozenset[Tree])
    assert_type(partial(reachable, calls.__getitem__)(("main",)), frozenset[str])
    assert_type(reachable(getter(Step, Step.following), (Step(),)), frozenset[Step])
    assert_type(reachable(getter(WritableStep, WritableStep.following), (WritableStep(),)), frozenset[WritableStep])
    assert_type(reachable(lambda step: step.following, (WritableStep(),)), frozenset[WritableStep])
    assert_type(reachable(getter(NamedStep, NamedStep.others), (NamedStep(),)), frozenset[NamedStep])


def reachable_takes_items_of_a_protocol(roots: list[HasNeeds]) -> None:
    def needs(item: HasNeeds) -> tuple[HasNeeds, ...]:
        return item.needs

    assert_type(reachable(needs, roots), frozenset[HasNeeds])


def group_by_keeps_the_types_of_the_key_and_the_items(
    trees: list[Tree], colored: list[Colored], sizes: dict[str, int]
) -> None:
    name_of = getter(Tree, Tree.name)

    assert_type(group_by(getter(Tree, Tree.name), trees), dict[str, tuple[Tree, ...]])
    assert_type(group_by(lambda tree: tree.size, trees), dict[int, tuple[Tree, ...]])
    assert_type(group_by(sizes.__getitem__, sizes), dict[int, tuple[str, ...]])
    assert_type(group_by(sizes.get, sizes), dict[int | None, tuple[str, ...]])
    assert_type(group_by(name_of, colored), dict[str, tuple[Colored, ...]])
    assert_type(group_by(getter(Colored, Colored.name), colored), dict[str, tuple[Colored, ...]])
    assert_type(partial(group_by, name_of)(trees), dict[str, tuple[Tree, ...]])


def count_by_keeps_the_type_of_the_key(trees: list[Tree], colored: list[Colored], sizes: dict[str, int]) -> None:
    name_of = getter(Tree, Tree.name)

    assert_type(count_by(getter(Tree, Tree.name), trees), dict[str, int])
    assert_type(count_by(lambda tree: tree.size, trees), dict[int, int])
    assert_type(count_by(sizes.__getitem__, sizes), dict[int, int])
    assert_type(count_by(name_of, colored), dict[str, int])
    assert_type(partial(count_by, name_of)(trees), dict[str, int])


def preorder_walks_items_of_the_type_of_the_root(calls: dict[str, tuple[str, ...]], colored: Colored) -> None:
    def children(tree: Tree) -> Iterator[Tree]:
        yield from tree.children

    children_of = getter(Tree, Tree.children)
    of_a_subclass: Iterator[Tree] = preorder(children_of, colored)

    assert_type(of_a_subclass, Iterator[Tree])
    assert_type(preorder(calls.__getitem__, "main"), Iterator[str])
    assert_type(preorder(lambda name: calls.get(name, ()), "main"), Iterator[str])
    assert_type(preorder(children_of, Tree("a")), Iterator[Tree])
    assert_type(preorder(children, Tree("a")), Iterator[Tree])
    assert_type(next(preorder(children_of, Tree("a"))), Tree)
    assert_type([tree.name for tree in preorder(children_of, Tree("a"))], list[str])
    assert_type(partial(preorder, calls.__getitem__)("main"), Iterator[str])
    assert_type(preorder(getter(Step, Step.following), Step()), Iterator[Step])
    assert_type(preorder(getter(WritableStep, WritableStep.following), WritableStep()), Iterator[WritableStep])
    assert_type(preorder(lambda step: step.following, WritableStep()), Iterator[WritableStep])


def preorder_takes_a_root_of_a_protocol(root: HasNeeds) -> None:
    def needs(item: HasNeeds) -> tuple[HasNeeds, ...]:
        return item.needs

    assert_type(preorder(needs, root), Iterator[HasNeeds])


def the_frozen_refusal_is_an_attribute_error() -> None:
    def handles(refusal: AttributeError) -> str:
        return str(refusal)

    assert_type(handles(FrozenInstanceError("cannot assign to field 'x'")), str)


def __copy___returns_the_concrete_struct_type() -> None:
    assert_type(Point(1, "two").__copy__(), Point)


def __deepcopy___returns_the_concrete_struct_type() -> None:
    assert_type(Point(1, "two").__deepcopy__({}), Point)


class CommandProtocol(Protocol):
    COMMAND: ClassVar[bytes]


class CarriesCommand(Struct):
    COMMAND: ClassVar[bytes] = b"carried"
    payload: int


def a_struct_satisfies_a_classvar_protocol_structurally() -> None:
    def reads(command: CommandProtocol) -> bytes:
        return command.COMMAND

    assert_type(reads(CarriesCommand(1)), bytes)
