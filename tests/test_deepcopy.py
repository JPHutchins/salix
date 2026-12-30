import copy
import weakref

import pytest
from platforms import (
    WITHOUT_CORE_DUMPS,
    adds_to_copy_atomic_types_in_place,
    printed_by_a_fresh_interpreter,
    recurses_through_c_until_recursion_error,
    starts_a_subprocess,
)

from salix import Struct


class Point(Struct):
    x: int
    y: str = "seven"


class Mutable(Struct, frozen=False):
    x: int


@pytest.fixture(params=["post_init", "init"])
def hooked(request):
    calls: list[int] = []

    if request.param == "post_init":

        class Hooked(Struct, frozen=False):
            x: int

            def __post_init__(self) -> None:
                calls.append(self.x)

    else:

        class Hooked(Struct, frozen=False):
            x: int

            def __init__(self, x: int) -> None:
                calls.append(x)
                self.x = x

    return Hooked, calls


class Shadowing(Struct):
    x: int

    def __deepcopy__(self, memo: dict) -> "Shadowing":
        return Shadowing(self.x + 1000)


class Dicted:
    pass


class WithDict(Struct, Dicted, frozen=False):
    x: int


class Impostor(Struct.__mro__[1], list):
    pass


def test_deepcopy_returns_a_distinct_equal_instance():
    point = Point(1, "two")
    copied = copy.deepcopy(point)

    assert copied is not point
    assert copied == point
    assert type(copied) is Point


def test_deepcopy_is_deep():
    holder = ["shared"]
    instance = Mutable(holder)
    copied = copy.deepcopy(instance)

    assert copied is not instance
    assert copied.x is not holder
    assert copied.x == holder


def test_an_unset_field_stays_unset_in_the_deep_copy():
    instance = Mutable(1)
    del instance.x
    copied = copy.deepcopy(instance)

    with pytest.raises(AttributeError):
        _ = copied.x
    assert "x=<unset>" in repr(copied)


def test_a_constructor_hook_does_not_run_on_the_deep_copy(hooked):
    hooked_class, calls = hooked
    source = hooked_class(1)
    copied = copy.deepcopy(source)

    assert copied == source
    assert calls == [1]


def test_a_body_deepcopy_shadows_the_mixin_one():
    copied = copy.deepcopy(Shadowing(1))

    assert copied == Shadowing(1001)


def test_a_mixin_subclass_that_is_not_a_struct_deepcopies_like_its_other_base():
    instance = Impostor([1, 2])
    instance.extra = ["world"]
    copied = copy.deepcopy(instance)

    assert type(copied) is Impostor
    assert copied == [1, 2]
    assert copied.extra == ["world"]
    assert copied.extra is not instance.extra


def test_the_instance_dict_is_copied_deeply():
    instance = WithDict(1)
    instance.extra = ["world"]
    copied = copy.deepcopy(instance)

    assert copied is not instance
    assert copied.x == 1
    assert copied.extra == ["world"]
    assert copied.__dict__ is not instance.__dict__
    assert copied.__dict__["extra"] is not instance.__dict__["extra"]


def test_a_field_named_like_a_mixin_deepcopy_method_is_refused_at_class_creation():
    with pytest.raises(TypeError, match="__deepcopy__"):
        class Colliding(Struct):
            __deepcopy__: int


def test_a_subclass_deepcopies_every_inherited_field():
    class Point3D(Point):
        z: float = 3.0

    copied = copy.deepcopy(Point3D(1, "two"))

    assert copied == Point3D(1, "two")
    assert copied.z == 3.0


def test_a_weakref_slot_is_not_carried_into_the_deep_copy():
    class Weak(Struct, weakref=True):
        x: int

    instance = Weak(1)
    source_ref = weakref.ref(instance)
    copied = copy.deepcopy(instance)
    copied_ref = weakref.ref(copied)

    assert copied == Weak(1)
    assert source_ref() is instance
    assert copied_ref() is copied


def test_a_nested_struct_is_deep_copied():
    class Inner(Struct):
        xs: list

    class Outer(Struct):
        inner: Inner

    inner = Inner([1, 2])
    outer = Outer(inner)
    copied = copy.deepcopy(outer)

    assert copied is not outer
    assert copied.inner is not inner
    assert copied.inner.xs is not inner.xs
    assert copied.inner.xs == [1, 2]


def test_a_value_shared_by_two_fields_is_copied_once():
    class Duo(Struct, frozen=False):
        first: object
        second: object

    holder = ["shared"]
    instance = Duo(holder, holder)
    copied = copy.deepcopy(instance)

    assert copied.first is copied.second
    assert copied.first is not holder


def test_a_co_base_deepcopy_is_deferred_to():
    class HasDeepcopy:
        def __deepcopy__(self, memo: dict) -> "HasDeepcopy":
            copied = HasDeepcopy()
            copied.was_copied = True

            return copied

    class RealStruct(Struct, HasDeepcopy, frozen=False):
        x: int

    copied = copy.deepcopy(RealStruct(1))

    assert type(copied) is HasDeepcopy
    assert copied.was_copied is True


def test_an_identity_co_base_deepcopy_result_is_not_memoized_like_copy_dot_py():
    class Identity:
        def __deepcopy__(self, memo: dict) -> "Identity":
            return self

    class RealStruct(Struct, Identity, frozen=False):
        x: int

    instance = RealStruct(1)
    memo = {}
    copied = copy.deepcopy(instance, memo)

    assert copied is instance
    assert id(instance) not in memo


def test_a_one_argument_classmethod_co_base_deepcopy_fails_like_copy_dot_py():
    class CM:
        @classmethod
        def __deepcopy__(cls) -> str:  # noqa: PLE0302
            return "cm-deepcopy"

    class RealStruct(Struct, CM, frozen=False):
        x: int

    with pytest.raises(TypeError, match="positional"):
        copy.deepcopy(RealStruct(1))


def test_a_two_argument_classmethod_co_base_deepcopy_receives_the_leaf_class_and_memo():
    class CM:
        @classmethod
        def __deepcopy__(cls, memo: dict) -> str:
            return f"got class {cls.__name__} and memo {id(memo)}"

    class RealStruct(Struct, CM, frozen=False):
        x: int

    memo = {}
    result = copy.deepcopy(RealStruct(7), memo)

    assert result == f"got class RealStruct and memo {id(memo)}"


def test_a_property_co_base_deepcopy_fails_like_copy_dot_py():
    class Prop:
        @property
        def __deepcopy__(self) -> str:  # noqa: PLE0302
            return "prop-deepcopy"

    class RealStruct(Struct, Prop, frozen=False):
        x: int

    with pytest.raises(TypeError, match=r"is not callable"):
        copy.deepcopy(RealStruct(1))


def test_a_member_descriptor_co_base_deepcopy_falls_through_like_copy_dot_py():
    class Slotted:
        __slots__ = ("__deepcopy__",)

    class RealStruct(Struct, Slotted, frozen=False):
        x: int

    copied = copy.deepcopy(RealStruct(1))

    assert type(copied) is RealStruct
    assert copied.x == 1


def test_a_none_co_base_deepcopy_is_treated_as_absent():
    class NoneDeepcopy:
        __deepcopy__ = None

    class RealStruct(Struct, NoneDeepcopy, frozen=False):
        x: int

    copied = copy.deepcopy(RealStruct(1))

    assert type(copied) is RealStruct
    assert copied.x == 1


def test_a_dispatch_table_copier_is_honored_for_a_real_struct():
    def special_deepcopy(instance):
        return (type(instance), (999, "seven"), None)

    copy.dispatch_table[Point] = special_deepcopy

    try:
        copied = copy.deepcopy(Point(1, "two"))

        assert copied == Point(999, "seven")
    finally:
        del copy.dispatch_table[Point]


def test_an_identity_dispatch_table_result_is_not_memoized_like_copy_dot_py():
    def identity_copier(instance):
        return "identity"

    copy.dispatch_table[Point] = identity_copier

    try:
        instance = Point(1, "two")
        memo = {}
        copied = copy.deepcopy(instance, memo)

        assert copied is instance
        assert id(instance) not in memo
    finally:
        del copy.dispatch_table[Point]


def test_a_dispatch_table_copier_is_honored_for_an_impostor():
    def special_deepcopy(instance):
        return (list, ([1, 2, 3],))

    copy.dispatch_table[Impostor] = special_deepcopy

    try:
        copied = copy.deepcopy(Impostor())

        assert type(copied) is list
        assert copied == [1, 2, 3]
    finally:
        del copy.dispatch_table[Impostor]


def test_an_impostor_delegates_to_a_co_base_deepcopy():
    class HasDeepcopy:
        def __deepcopy__(self, memo: dict) -> "HasDeepcopy":
            copied = HasDeepcopy()
            copied.was_copied = True

            return copied

    class ImpostorWithDeepcopy(Struct.__mro__[1], list, HasDeepcopy):
        pass

    copied = copy.deepcopy(ImpostorWithDeepcopy())

    assert type(copied) is HasDeepcopy
    assert copied.was_copied is True


def test_an_impostor_with_reduce_ex_none_falls_back_to_reduce():
    class Special(Struct.__mro__[1], list):
        __reduce_ex__ = None

        def __reduce__(self):
            return (list, ([1, 2, 3],))

    copied = copy.deepcopy(Special())

    assert type(copied) is list
    assert copied == [1, 2, 3]


def test_an_impostor_string_reduce_result_is_not_memoized_like_copy_dot_py():
    class StringReduce(Struct.__mro__[1], list):
        __reduce_ex__ = None

        def __reduce__(self):
            return "identity"

    instance = StringReduce()
    memo = {}
    copied = copy.deepcopy(instance, memo)

    assert copied is instance
    assert id(instance) not in memo


def test_an_uncopyable_impostor_raises_copy_dot_error():
    class Uncopyable(Struct.__mro__[1], list):
        __reduce_ex__ = None
        __reduce__ = None

    with pytest.raises(
        copy.Error, match=r"un\(deep\)copyable object of type <class '.*Uncopyable'>"
    ):
        copy.deepcopy(Uncopyable())


def test_a_falsy_reduce_ex_is_called_like_copy_dot_py():
    class FalsyReduceEx(Struct.__mro__[1], list):
        __reduce_ex__ = 0

        def __reduce__(self):
            return (list, ([7, 8],))

    with pytest.raises(TypeError):
        copy.deepcopy(FalsyReduceEx())


def test_a_non_struct_base_slot_is_deep_copied():
    class WithSlots:
        __slots__ = ("a",)

    class S(Struct, WithSlots, frozen=False):
        x: int

    instance = S(1)
    instance.a = ["base-slot-value"]
    copied = copy.deepcopy(instance)

    assert copied is not instance
    assert copied.x == 1
    assert copied.a == ["base-slot-value"]
    assert copied.a is not instance.a

    bare = copy.deepcopy(S(2))

    with pytest.raises(AttributeError):
        _ = bare.a


def test_a_self_reference_in_a_field_resolves_to_the_copy():
    class Loop(Struct, frozen=False):
        other: object = None

    instance = Loop()
    instance.other = instance
    copied = copy.deepcopy(instance)

    assert copied is not instance
    assert copied.other is copied


def test_a_self_reference_in_the_instance_dict_resolves_to_the_copy():
    class Loop(Struct, Dicted, frozen=False):
        other: object = None

    instance = Loop()
    instance.extra = instance
    copied = copy.deepcopy(instance)

    assert copied is not instance
    assert copied.extra is copied


def test_a_cycle_between_two_structs_resolves_to_the_copies():
    class Node(Struct, frozen=False):
        peer: object = None

    first = Node()
    second = Node()
    first.peer = second
    second.peer = first
    copied_first = copy.deepcopy(first)

    assert copied_first.peer is not second
    assert copied_first.peer.peer is copied_first


def test_a_user_memo_can_presupply_the_copy():
    instance = Point(1, "two")
    stand_in = Point(9, "nine")
    memo = {id(instance): stand_in}
    copied = copy.deepcopy(instance, memo)

    assert copied is stand_in

    assert instance.__deepcopy__(memo) is stand_in


def test_a_falsy_dispatch_table_entry_is_skipped_on_deepcopy():
    copy.dispatch_table[Point] = 0

    try:
        copied = copy.deepcopy(Point(1, "two"))

        assert copied == Point(1, "two")
    finally:
        del copy.dispatch_table[Point]


def test_a_non_dict_memo_is_refused():
    with pytest.raises(TypeError, match="must be a dict"):
        Point(1, "two").__deepcopy__(None)


def test_a_non_dict_memo_is_refused_for_an_impostor_too():
    with pytest.raises(TypeError, match="must be a dict"):
        Impostor([1]).__deepcopy__(None)


def test_a_rebound_mixin_deepcopy_does_not_reenter_forever():
    class Pin(Struct):
        x: int
        __deepcopy__ = Struct.__deepcopy__

    copied = copy.deepcopy(Pin(1))

    assert type(copied) is Pin
    assert copied == Pin(1)


def test_a_direct_protocol_call_registers_the_deferred_result():
    class HasDeepcopy:
        def __deepcopy__(self, memo: dict) -> "HasDeepcopy":
            copied = HasDeepcopy()
            copied.was_copied = True

            return copied

    class RealStruct(Struct, HasDeepcopy, frozen=False):
        x: int

    instance = RealStruct(1)
    memo = {}
    result = instance.__deepcopy__(memo)

    assert memo[id(instance)] is result


def test_a_failed_deepcopy_leaves_no_partial_shell_in_the_memo():
    class Uncopyable:
        def __deepcopy__(self, memo: dict):
            raise ValueError("no")

    class Holder(Struct):
        first: object
        second: object = None

    instance = Holder(Uncopyable())
    memo = {}

    with pytest.raises(ValueError, match="no"):
        copy.deepcopy(instance, memo)

    assert id(instance) not in memo


def test_a_field_that_clears_the_memo_still_raises_its_own_exception():
    class Saboteur:
        def __deepcopy__(self, memo: dict):
            memo.clear()
            raise ValueError("the field's own error")

    class Holder(Struct):
        field: Saboteur

    with pytest.raises(ValueError, match="the field's own error"):
        copy.deepcopy(Holder(Saboteur()))


class Bag(Struct):
    number: int
    items: list
    builtin_class: type
    struct_class: type


def a_bag() -> Bag:
    return Bag(10**20, [1, "two", [3.0, {"four": [5]}], Point(6)], int, Point)


@pytest.mark.parametrize("field", ["number", "items", "builtin_class", "struct_class"])
@pytest.mark.parametrize("seed", [None, "seeded"])
def test_a_seeded_memo_answers_each_field_as_it_answers_copy_dot_deepcopy(field: str, seed: object):
    bag = a_bag()
    value = getattr(bag, field)

    assert getattr(copy.deepcopy(bag, {id(value): seed}), field) == copy.deepcopy(
        value, {id(value): seed}
    )


class PlainPoint:
    def __init__(self, x: int) -> None:
        self.x = x


@pytest.mark.parametrize("seed", [None, "seeded"])
def test_a_seeded_memo_answers_for_the_struct_as_it_answers_for_a_plain_class(seed: object):
    struct_value = Point(1)
    plain_value = PlainPoint(1)

    struct_copy = copy.deepcopy(struct_value, {id(struct_value): seed})
    plain_copy = copy.deepcopy(plain_value, {id(plain_value): seed})

    assert (struct_copy is seed) == (plain_copy is seed)
    assert struct_copy is seed or (struct_copy == struct_value and struct_copy is not struct_value)


@pytest.mark.parametrize("seed", [None, "seeded"])
def test_a_direct_deepcopy_call_reads_a_seeded_memo_as_copy_dot_deepcopy_reads_it(seed: object):
    struct_value = Point(1)
    plain_value = PlainPoint(1)

    struct_copy = struct_value.__deepcopy__({id(struct_value): seed})
    plain_copy = copy.deepcopy(plain_value, {id(plain_value): seed})

    assert (struct_copy is seed) == (plain_copy is seed)
    assert struct_copy is seed or (struct_copy == struct_value and struct_copy is not struct_value)


@starts_a_subprocess
@pytest.mark.parametrize(
    ("first_use", "seed"),
    [
        ("del copy.deepcopy", "seeded"),
        ("copy.deepcopy = lambda value, memo=None: 'stub'", "seeded"),
        ("copy.deepcopy = lambda value, memo=None: 'stub'", None),
    ],
)
def test_the_first_struct_deepcopy_reads_a_seeded_memo_without_calling_copy_dot_deepcopy(
    first_use: str, seed: object
):
    assert printed_by_a_fresh_interpreter(f"""
        import copy
        import salix
        class Point(salix.Struct):
            x: int
        class PlainPoint:
            def __init__(self, x):
                self.x = x
        seed = {seed!r}
        plain = PlainPoint(1)
        expected = copy.deepcopy(plain, {{id(plain): seed}}) is seed
        point = Point(1)
        {first_use}
        print((point.__deepcopy__({{id(point): seed}}) is seed) == expected)
    """) == "True"


def test_the_memo_records_what_copy_dot_deepcopy_records(monkeypatch: pytest.MonkeyPatch):
    bag = a_bag()
    mirrored: dict = {}
    copy.deepcopy(bag, mirrored)
    stdlib_deepcopy = copy.deepcopy
    monkeypatch.setattr(copy, "deepcopy", lambda value, memo=None: stdlib_deepcopy(value, memo))
    delegated: dict = {}
    copy.deepcopy(bag, delegated)

    assert [key for key in mirrored if key != id(mirrored)] == [
        key for key in delegated if key != id(delegated)
    ]
    assert list(map(id, mirrored[id(mirrored)])) == list(map(id, delegated[id(delegated)]))


def test_a_replaced_deepcopy_sees_every_field(monkeypatch: pytest.MonkeyPatch):
    bag = a_bag()
    copy.deepcopy(bag)
    stdlib_deepcopy = copy.deepcopy
    seen: list[object] = []

    def recording(value: object, memo: dict | None = None) -> object:
        seen.append(value)
        return stdlib_deepcopy(value, memo)

    monkeypatch.setattr(copy, "deepcopy", recording)
    copy.deepcopy(bag)

    fields = (bag.number, bag.items, bag.builtin_class, bag.struct_class)

    assert [value for value in seen if any(value is field for field in fields)] == list(fields)


@pytest.mark.parametrize("registered", [int, list])
def test_a_registered_dispatch_copier_answers_as_it_answers_copy_dot_deepcopy(
    registered: type, monkeypatch: pytest.MonkeyPatch
):
    bag = a_bag()
    monkeypatch.setitem(copy._deepcopy_dispatch, registered, lambda value, memo: "registered")

    assert copy.deepcopy(bag).number == copy.deepcopy(bag.number)
    assert copy.deepcopy(bag).items == copy.deepcopy(bag.items)


def test_a_list_holding_itself_resolves_to_the_copy():
    items: list = []
    items.append(items)
    duplicate = copy.deepcopy(Bag(1, items, int, Point))

    assert duplicate.items is not items
    assert duplicate.items[0] is duplicate.items


def test_a_list_subclass_field_is_copied_by_its_own_hook():
    class Hooked(list):
        def __deepcopy__(self, memo: dict) -> str:
            return "hooked"

    assert copy.deepcopy(Bag(1, Hooked(), int, Point)).items == "hooked"


@recurses_through_c_until_recursion_error
def test_a_deeply_nested_list_field_raises_recursion_error_like_copy_dot_deepcopy():
    nested: list = []
    for _ in range(100_000):
        nested = [nested]

    with pytest.raises(RecursionError):
        copy.deepcopy(nested)
    with pytest.raises(RecursionError):
        copy.deepcopy(Bag(1, nested, int, Point))


@starts_a_subprocess
@pytest.mark.parametrize("deepcopy", ("copy.deepcopy(original, memo)", "original.__deepcopy__(memo)"))
def test_a_deepcopy_remembers_a_list_that_its_element_removes(deepcopy: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
import copy
import gc
import weakref
import salix
class Current(salix.Struct, frozen=False):
    first: object
class RemovesTheList:
    def __deepcopy__(self, memo):
        for found in gc.get_objects():
            if type(found) is Current:
                found.first = None
        return 5
class Element:
    def __deepcopy__(self, memo):
        return self
original = Current([RemovesTheList(), Element()])
alive = weakref.ref(original.first[1])
memo = {{}}
copied = {deepcopy}
remembered = memo.pop(id(memo))
memo.clear()
del copied
gc.collect()
print(alive() is not None)
""") == "True"


@starts_a_subprocess
@pytest.mark.parametrize("name", ("field", "slot"))
@pytest.mark.parametrize("deepcopy", ("copy.deepcopy(original)", "original.__deepcopy__({})"))
def test_a_deepcopy_sets_a_value_that_its_hook_deletes(name: str, deepcopy: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
import copy
import gc
import salix
class Base:
    __slots__ = ("slot",)
class Current(salix.Struct, Base, frozen=False):
    field: object
class DeletesItself:
    def __deepcopy__(self, memo):
        for found in gc.get_objects():
            if type(found) is Current:
                del found.{name}
        return 5
original = Current(1)
original.slot = 2
original.{name} = DeletesItself()
print({deepcopy}.{name}, hasattr(original, "{name}"))
""") == "5 False"


@starts_a_subprocess
def test_a_copied_default_sets_a_class_that_the_hash_of_its_metaclass_deletes() -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
import gc
import salix
class Current(salix.Struct, frozen=False):
    field: object
deleted = []
class DeletesTheField(type):
    def __hash__(cls):
        for found in gc.get_objects():
            if type(found) is Current and found is not default and hasattr(found, "field"):
                del found.field
                deleted.append(True)
        return type.__hash__(cls)
class Meta(type, metaclass=DeletesTheField):
    pass
class Held(metaclass=Meta):
    pass
default = Current(Held)
class Outer(salix.Struct):
    held: object = default
deleted.clear()
print(Outer().held.field is Held, deleted[:1])
""") == "True [True]"


ATOMIC_TYPES_THAT_CHANGE = """
import copy
import gc
import sys
import weakref
import salix

class Odd:
    pass

class Other:
    pass

def exchange(removed, added):
    copy._atomic_types.discard(removed)
    copy._atomic_types.add(added)

def replace_the_set(change):
    copy._atomic_types = change(set(copy._atomic_types))

CHANGES = {
    "add a type": lambda: copy._atomic_types.add(Other),
    "remove an added type": lambda: copy._atomic_types.discard(Odd),
    "remove a built-in type": lambda: copy._atomic_types.discard(range),
    "remove int": lambda: copy._atomic_types.discard(int),
    "exchange an added type": lambda: exchange(Odd, Other),
    "exchange a built-in type": lambda: exchange(range, Other),
    "keep one type": lambda: copy._atomic_types.intersection_update({range}),
    "replace the set and add a type": lambda: replace_the_set(lambda types: types | {Other}),
    "replace the set and remove a type": lambda: replace_the_set(lambda types: types - {range}),
}
VALUES = {"odd": Odd(), "other": Other(), "range": range(3), "int": 5, "str": "text"}

def made(Struct):
    class Holder(Struct, frozen=False):
        value: object

    return Holder

def kept(Holder):
    def keeps(copied):
        return [name for name, value in VALUES.items() if copied(value) is value]

    by_deepcopy = keeps(lambda value: Holder(value).__deepcopy__({}).value)
    by_default = keeps(lambda value: type(salix.Struct)(
        "Outer", (salix.Struct,), {"__annotations__": {"held": object}, "held": Holder(value), "__module__": "m"}
    )().held.value)

    return " ".join(by_deepcopy) if by_deepcopy == by_default else (by_deepcopy, by_default)

copy._atomic_types.add(Odd)
copy._deepcopy_dispatch.update(dict.fromkeys((int, str), lambda value, memo: [value]))
"""

EVERY_VALUE_IS_ATOMIC = "odd range int str"
KEPT_AFTER = {
    "add a type": "odd other range int str",
    "remove an added type": "range int str",
    "remove a built-in type": "odd int str",
    "remove int": "odd range str",
    "exchange an added type": "other range int str",
    "exchange a built-in type": "odd other int str",
    "keep one type": "range",
    "replace the set and add a type": "odd other range int str",
}


@adds_to_copy_atomic_types_in_place
@starts_a_subprocess
@pytest.mark.parametrize(
    ("change", "expected"), [*KEPT_AFTER.items(), ("replace the set and remove a type", EVERY_VALUE_IS_ATOMIC)]
)
def test_a_deepcopy_sees_a_change_of_the_atomic_types_after_the_first(change: str, expected: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{ATOMIC_TYPES_THAT_CHANGE}
Holder = made(salix.Struct)
print(kept(Holder))
CHANGES[{change!r}]()
print(kept(Holder))
""") == f"{EVERY_VALUE_IS_ATOMIC}\n{expected}"


@adds_to_copy_atomic_types_in_place
@starts_a_subprocess
@pytest.mark.parametrize(
    ("change", "expected"), [*KEPT_AFTER.items(), ("replace the set and remove a type", "odd int str")]
)
def test_the_first_deepcopy_sees_a_change_of_the_atomic_types_before_it(change: str, expected: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{ATOMIC_TYPES_THAT_CHANGE}
CHANGES[{change!r}]()
print(kept(made(salix.Struct)))
""") == expected


@adds_to_copy_atomic_types_in_place
@starts_a_subprocess
def test_each_salix_module_looks_at_the_atomic_types_itself() -> None:
    assert printed_by_a_fresh_interpreter(f"""{ATOMIC_TYPES_THAT_CHANGE}
First = made(salix.Struct)
print(kept(First))
first_module = weakref.ref(sys.modules["salix"])
for name in [name for name in sys.modules if name == "salix" or name.startswith("salix.")]:
    del sys.modules[name]
exchange(int, Other)
import salix
Second = made(salix.Struct)
print(kept(Second))
del First
gc.collect()
gc.collect()
print(first_module() is None, kept(Second))
""").splitlines() == [EVERY_VALUE_IS_ATOMIC, "odd other range str", "True odd other range str"]
