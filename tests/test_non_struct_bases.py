import array
import collections
import dataclasses

import pytest
from platforms import (
    WITHOUT_CORE_DUMPS,
    printed_by_a_fresh_interpreter,
    starts_a_subprocess,
)

from salix import Struct


class Base(Struct):
    x: object


class Equal:  # noqa: PLW1641
    """Equality without a hash, so Python's own rule makes it unhashable and
    salix has to leave that alone rather than bind a hash beside it.
    """

    def __eq__(self, other: object) -> bool:
        return True


class Paired:
    def __eq__(self, other: object) -> bool:
        return True

    def __hash__(self) -> int:
        return 7


class Inert:
    pass


class Raising:
    def __get__(self, instance: object, owner: type | None = None) -> object:
        raise RuntimeError("no equality here")


class Hostile:  # noqa: PLW1641
    __eq__ = Raising()  # type: ignore[assignment]


def test_a_non_struct_eq_ahead_of_the_struct_base_takes_the_hash_with_it():
    """The reported shape. Before, `len({B(1), B(2)}) == 2` for two instances
    that compared equal -- so neither could find the other in a dict.
    """

    class B(Equal, Base):
        y: object = 0

    assert B.__eq__ is Equal.__eq__
    assert B(1, 0) == B(2, 0)

    with pytest.raises(TypeError, match="unhashable type: 'B'"):
        hash(B(1, 0))


def test_a_struct_base_does_not_change_what_the_class_body_asked_for():
    """Not salix's rule but Python's, which is the argument for following it: a
    body that defines __eq__ and not __hash__ is unhashable.

    Stated as a comparison rather than as a fact about `Plain` alone -- on its
    own that is CPython semantics with no salix in it, and would pass with the
    package removed. What is worth asserting is that adding a struct base does
    not change the answer.
    """

    class Plain(Equal):
        pass

    class WithAStructBase(Equal, Base):
        y: object = 0

    assert Plain.__hash__ is None
    assert WithAStructBase.__hash__ is Plain.__hash__


def test_a_base_that_pairs_them_keeps_its_pair():
    """Equality and the hash beside it both come from the base, so they agree
    -- which is the whole requirement. salix binds neither.
    """

    class B(Paired, Base):
        y: object = 0

    assert B(1, 0) == B(2, 0)
    assert (B(1, 0) != B(2, 0)) is False
    assert hash(B(1, 0)) == hash(B(2, 0)) == 7
    assert len({B(1, 0), B(2, 0)}) == 1


def test_a_base_with_no_equality_of_its_own_decides_nothing():
    """object's __eq__ is the absence of one, so the struct base behind is what
    answers.

    Only the outcome is asserted, not that the search "passes over" the inert
    base -- stopping there and continuing past it are indistinguishable from
    outside when nothing follows. The test below is the one that tells them
    apart, by putting a base that does answer behind the inert one.
    """

    class B(Inert, Base):
        y: object = 0

    assert B(1, 0) == B(1, 0)
    assert B(1, 0) != B(2, 0)
    assert hash(B(1, 0)) == hash(B(1, 0))


def test_and_it_does_not_stop_the_search_short():
    """Inert first, then the base that does answer: the loop has to keep
    looking rather than take the first base it is handed.
    """

    class B(Inert, Equal, Base):
        y: object = 0

    assert B(1, 0) == B(2, 0)

    with pytest.raises(TypeError, match="unhashable type"):
        hash(B(1, 0))


def test_the_struct_base_behind_it_still_answers_when_it_comes_first():
    """The order that was never broken, asserted so the fix cannot be read as
    "a non-struct base always wins". _StructMixin is an ancestor of the struct
    base and so precedes an unrelated co-base in the MRO.
    """

    class B(Base, Equal):
        y: object = 0

    class Reversed(Equal, Base):
        y: object = 0

    assert B.__eq__ is not Equal.__eq__
    assert Reversed.__eq__ is Equal.__eq__

    assert (B(1, 0) == B(2, 0)) is False
    assert (Reversed(1, 0) == Reversed(2, 0)) is True
    assert hash(B(1, 0)) != hash(B(2, 0))


def test_a_subclass_inherits_the_deferral():
    """The class records that its equality came from a body, so its own
    children do not bind a hash beside it either.
    """

    class B(Equal, Base):
        y: object = 0

    class Child(B):
        z: object = 0

    assert Child(1, 0, 0) == Child(2, 0, 0)
    assert Child.__hash__ is None


def test_turning_equality_off_takes_the_class_back():
    """A class that changes the eq option has salix's binding written into its
    own namespace, which the lookup reaches before any base -- so the co-base's
    equality is overridden rather than deferred to, and identity is consistent
    with the identity hash bound beside it.
    """

    class B(Equal, Base, eq=False):
        y: object = 0

    assert B(1, 0) != B(1, 0)
    assert len({B(1, 0), B(1, 0)}) == 2


def test_asking_for_the_equality_it_already_has_does_not_take_it_back():
    """`eq=True` over a base already recording eq=True is not a transition, so
    nothing is rebound and the co-base's __eq__ still answers. That a keyword
    matching the inherited value does nothing is #76 and is not this fix's to
    change; what this fix changes is the hash beside it, which no longer
    contradicts the equality that won.
    """

    class B(Equal, Base, eq=True):
        y: object = 0

    assert B(1, 0) == B(2, 0)
    assert B.__hash__ is None


def test_a_struct_with_no_co_base_is_untouched():
    """The regression this fix caused once and the tests caught: _StructMixin
    is the only base Struct itself has, and its metaclass is plain `type`, so
    it is not a struct class and reaches the same lookup a co-base does. Its
    __eq__ is salix's, not a body's -- counted wrongly, every struct in the
    world inherits "my equality came from a class body" from the root.
    """

    class Mutable(Struct, frozen=False):
        x: object

    class Frozen(Struct):
        x: object

    assert Mutable.__hash__ is None
    assert Frozen.__hash__ is not None
    assert hash(Frozen(1)) == hash(Frozen(1))


def test_equality_and_inequality_agree_when_a_co_base_answers():
    """The half the first version of this fix left behind: it deferred the
    hash to the co-base and left `__ne__` resolving to the mixin's structural
    one, so `a == b` and `a != b` were both true -- #58's shape reached through
    an inherited __eq__ rather than a body-written one.
    """

    class B(Equal, Base):
        y: object = 0

    one, other = B(1, 0), B(2, 0)

    assert one == other
    assert (one != other) is False


def test_a_co_base_supplying_only_a_hash_still_gets_salixs():
    """Deliberate, though not because the co-base's hash would be *wrong*: a
    constant hash is a legal partner for structural equality, since the rule is
    only that equal instances hash alike.

    The reason is that the co-base supplies no `__eq__`, so the struct base's
    structural equality answers and salix owns the pair -- and its half is the
    one that tells values apart.

    Asserted as structural rather than merely "not the co-base's", which an
    identity hash would satisfy too.
    """

    class Hashed:
        __hash__ = 5

    class H(Hashed, Base):
        y: object = 0

    assert H(1, 0) == H(1, 0)
    assert hash(H(1, 0)) == hash(H(1, 0))
    assert hash(H(1, 0)) != hash(H(2, 0))
    assert hash(H(1, 0)) == hash((1, 0))


def test_a_body_that_writes_its_own_equality_is_not_asked_for_a_bases():
    """The other half of the gate, and the half nothing pinned: removing
    `!body_defines_eq` from the condition leaves every other test here green
    while refusing this class again.

    A body `__eq__` sits in the class's own dict ahead of every base, so no
    co-base's equality is ever resolved and `bind_not_equal` fires on the body
    alone. Reading Hostile's `__eq__` to decide something already decided is
    what refused it.
    """

    class B(Hostile, Base):  # noqa: PLW1641
        def __eq__(self, other: object) -> bool:
            return True

    assert B(1) == B(2)
    assert (B(1) != B(2)) is False
    assert B.__hash__ is None


def test_a_class_that_throws_that_equality_away_is_not_asked_for_it():
    """The bases are read only where the answer can be used.

    `eq=False` rebinds all six comparison names into this class's own
    namespace, so whatever the co-bases resolve is discarded -- and the
    justification above does not carry here either, because `==` is object's
    and never reaches the descriptor. Asking anyway refused a class with
    nothing wrong with it.
    """

    class B(Hostile, Base, eq=False):
        y: object = 0

    assert B(1, 0) != B(1, 0)


def test_the_first_struct_bases_record_wins_over_a_later_bases_body_equality():
    """The first struct base's record is what the option asks for, and the
    settle binds it over the MRO: a later struct base's body `__eq__` is
    shadowed by the structural pair, hash beside it included.
    """

    class WithBodyEq(Base):
        def __eq__(self, other: object) -> bool:
            return True

        def __hash__(self) -> int:
            return 7

    class Plain(Base):
        pass

    class B(Plain, WithBodyEq):
        pass

    assert B(1) != B(2)
    assert B(1) == B(1)
    assert hash(B(1)) == hash(B(1))


def test_a_multi_base_class_recording_identity_keeps_the_identity_pair():
    """eq=False binds object's identity pair, and the settle must not swap the
    structural slots in over it: two instances compare unequal and hash
    differently."""

    class ByIdentity(Base, eq=False):
        pass

    class Plain(Base):
        pass

    class C(ByIdentity, Plain):
        pass

    one = C(1)
    other = C(1)

    assert one != other
    assert hash(one) != hash(other)


def test_the_first_struct_bases_body_repr_keeps_answering():
    """A body __repr__ on the first struct base is the record, and the settle
    leaves it answering where the single-base path always did."""

    class WithBodyRepr(Base):
        def __repr__(self) -> str:
            return "the body repr"

    class Plain(Base):
        pass

    class C(WithBodyRepr, Plain):
        pass

    assert repr(C(1)) == "the body repr"


def test_a_later_bases_body_ne_does_not_survive_beside_the_structural_pair():
    """The pair is bound as a pair: when the structural eq answers, a later
    base's body __ne__ is rebound over, not left answering beside it."""

    class WithBodyNe(Base):
        def __ne__(self, other: object) -> bool:
            return False

    class Plain(Base):
        pass

    class C(Plain, WithBodyNe):
        pass

    assert C(1) != C(2)


def test_the_class_bodys_own_ne_answers_like_the_single_base_path():
    """A body __ne__ in the class's own namespace is the class's own rule, and
    the slot repair must yield to it the way the single-base path does."""

    class Second(Struct):
        pass

    class C(Base, Second):
        def __ne__(self, other: object) -> bool:
            return False

    assert (C(1) != C(2)) is False


def test_a_later_bases_body_repr_is_shadowed_by_the_record():
    """The first struct base's own body __repr__ keeps answering, but a later
    base's is shadowed: the record's repr is what the class does."""

    class Later(Base):
        def __repr__(self) -> str:
            return "the later repr"

    class Plain(Base):
        pass

    class C(Plain, Later):
        pass

    assert repr(C(1)).startswith(f"{C.__qualname__}(")


def test_a_co_base_that_paired_them_itself_keeps_its_own_inequality():
    """The other half of the __ne__ fix, and the half nothing pinned.

    A co-base supplying `__eq__` alone gets object's derived `__ne__` bound
    over the mixin's structural one. A co-base that wrote both has already
    paired them, and salix binds nothing -- forcing the flag true keeps every
    other test in this file green, so without this the guard could go.
    """

    class Paired_:  # noqa: PLW1641
        def __eq__(self, other: object) -> bool:
            return True

        def __ne__(self, other: object) -> bool:
            return True

    class B(Paired_, Base):
        y: object = 0

    assert B.__ne__ is Paired_.__ne__
    assert "__ne__" not in vars(B)
    assert (B(1, 0) == B(2, 0)) is True
    assert (B(1, 0) != B(2, 0)) is True


def test_a_co_base_derived_from_the_mixin_does_not_count_as_having_paired_them():
    """The mixin is a permitted base, so a co-base can derive from it and still
    write its own `__eq__`. Its `__ne__` then resolves to the *structural* one,
    which is the answer being displaced rather than a pairing to leave alone --
    and reading it as a pairing left `==` and `!=` both true.
    """

    class FromTheMixin(Struct.__mro__[1]):  # type: ignore[misc,name-defined]  # noqa: PLW1641
        __slots__ = ()

        def __eq__(self, other: object) -> bool:
            return True

    class B(FromTheMixin, Base):
        y: object = 0

    assert (B(1, 0) == B(2, 0)) is True
    assert (B(1, 0) != B(2, 0)) is False


def test_a_co_base_between_two_struct_bases_answers_equality_with_the_hash_paired():
    """A co-base sits between two struct bases where the pre-build walk never
    saw it, and the settle honours it the way the single-base path does: its
    body __eq__ answers, and the hash beside it is Python's own pairing —
    unhashable, since the co-base wrote no __hash__.
    """

    class Second(Struct):
        pass

    class Equality:  # noqa: PLW1641
        def __eq__(self, other: object) -> bool:
            return True

    class B(Second, Equality, Base):
        pass

    assert B(1) == B(2)
    assert (B(1) != B(2)) is False

    with pytest.raises(TypeError, match="unhashable type: 'B'"):
        hash(B(1))


def test_equality_and_inequality_may_come_from_different_co_bases():
    """`__ne__` is a separate question over the same bases, and reading it off
    whichever base supplied `__eq__` answered about the wrong class.

    Here the first co-base supplies equality and the second supplies
    inequality, which is what plain Python resolves too -- so salix has nothing
    to derive and must leave the second one's alone.
    """

    class NotEqual:
        def __ne__(self, other: object) -> str:
            return "from the second base"

    class B(Equal, NotEqual, Base):
        y: object = 0

    class Plain(Equal, NotEqual):
        pass

    assert B.__ne__ is NotEqual.__ne__
    assert Plain.__ne__ is NotEqual.__ne__
    assert (B(1, 0) != B(2, 0)) == "from the second base"


@pytest.mark.parametrize("name", ["__eq__", "__ne__", "__hash__"])
def test_no_attribute_of_a_co_base_is_ever_fetched(name):
    """Which base supplies the equality is read from the class dicts, not by
    fetching the attribute -- so a descriptor that raises cannot stop a class
    being defined.

    Every earlier shape of this fix fetched, and each time the set of names it
    fetched grew a review found another class that had built before and no
    longer did. Asking the dicts runs nothing.
    """

    hostile = type("Hostile", (), {name: Raising()})

    built = type(Struct)(
        "B", (hostile, Base), {"__annotations__": {"y": object}}
    )

    assert built(1, 0).x == 1


def test_a_body_that_writes_object_equality_has_still_written_one():
    """`__eq__ = object.__eq__` is how a body opts out of an inherited
    equality, and Python treats it as a definition -- the class is unhashable
    for it. Fetching the attribute could never tell it from not defining one,
    because the value is object's either way; the class dict can.
    """

    class OptedOut:  # noqa: PLW1641
        __eq__ = object.__eq__

    class B(OptedOut, Base):
        y: object = 0

    class Plain(OptedOut):
        pass

    assert Plain.__hash__ is None
    assert B.__hash__ is None
    assert (B(1, 0) == B(1, 0)) is False
    assert (B(1, 0) != B(1, 0)) is True


@pytest.mark.parametrize("co_base", [frozenset, array.array, float, complex], ids=lambda co_base: co_base.__name__)
def test_a_co_base_that_sets_up_its_instances_in_new_is_refused(co_base):
    with pytest.raises(TypeError, match=f"a struct cannot extend {co_base.__name__}"):

        class Over(co_base, Struct):
            a: int = 0


@pytest.mark.parametrize(
    ("co_base", "add"),
    [
        (dict, lambda instance: instance.__setitem__("k", 1)),
        (list, lambda instance: instance.append(1)),
        (set, lambda instance: instance.add(1)),
        (bytearray, lambda instance: instance.extend(b"k")),
        (collections.OrderedDict, lambda instance: instance.__setitem__("k", 1)),
        (collections.deque, lambda instance: instance.append(1)),
    ],
    ids=lambda value: getattr(value, "__name__", ""),
)
def test_a_co_base_with_its_own_init_still_constructs(co_base, add):
    class Over(co_base, Struct, frozen=False):
        a: int = 0

        def __new__(cls, *args: object) -> object:
            return super().__new__(cls, *args)

    instance = Over()
    add(instance)

    assert (len(instance), instance.a) == (1, 0)


def test_a_body_new_is_refused_rather_than_skipped():
    with pytest.raises(TypeError, match=r"WithNew\.__new__ cannot be used on a struct without an __init__ of its own"):

        class WithNew(Struct):
            x: int

            def __new__(cls, *args: object, **kwargs: object) -> object:
                return super().__new__(cls)


def test_a_python_base_new_runs_for_a_struct_with_its_own_init_like_stock_dataclasses():
    class Marking:
        def __new__(cls, *args: object, **kwargs: object) -> object:
            instance = super().__new__(cls)
            instance.marker = "set in __new__"
            return instance

    @dataclasses.dataclass
    class Stock(Marking):
        x: int = 0

    class Ours(Marking, Struct, frozen=False):
        x: int = 0

        def __init__(self, x: int = 0) -> None:
            self.x = x

    for Class in (Stock, Ours):
        instance = Class(3)

        assert (instance.x, instance.marker) == (3, "set in __new__")


def test_a_python_base_new_is_refused_for_a_struct_without_its_own_init():
    class Marking:
        def __new__(cls, *args: object, **kwargs: object) -> object:
            return super().__new__(cls)

    with pytest.raises(TypeError, match=r"Marking\.__new__ cannot be used on a struct without an __init__ of its own"):

        class Ours(Marking, Struct, frozen=False):
            x: int = 0


def test_object_new_assigned_in_the_body_is_object_s_and_builds():
    class Aliased(Struct, frozen=False):
        x: int = 0
        __new__ = object.__new__

    assert Aliased(3).x == 3


def test_object_new_assigned_over_a_co_base_that_sets_up_in_new_is_refused():
    with pytest.raises(TypeError, match="a struct cannot extend frozenset"):

        class Aliased(frozenset, Struct):
            a: int = 0
            __new__ = object.__new__


def test_a_foreign_c_new_that_cpython_never_installs_builds():
    class Borrowed(Struct, frozen=False):
        x: int = 0
        __new__ = dict.__new__

    assert Borrowed(3).x == 3


@pytest.mark.parametrize("dispatched", [staticmethod(object.__new__), "xyz".upper], ids=["staticmethod", "bound builtin"])
def test_a_new_cpython_dispatches_is_refused_under_the_class_s_own_name(dispatched):
    with pytest.raises(TypeError, match=r"Dispatching\.__new__ cannot be used on a struct without an __init__ of its own"):
        type(Struct)("Dispatching", (Struct,), {"__annotations__": {"x": int}, "x": 0, "__new__": dispatched})


BUILTINS_THAT_REFUSE_INSTANCES = {
    "csv_reader": "type(csv.reader([]))",
    "csv_writer": "type(csv.writer(io.StringIO()))",
    "hash": "__import__('_hashlib').HASH",
    "extendable_hash": "__import__('_hashlib').HASHXOF",
    "ctypes_data": "ctypes.Structure.__base__",
    "code_lines": "type((lambda: None).__code__.co_lines())",
    "code_positions": "type((lambda: None).__code__.co_positions())",
    "pickler_memo": "type(__import__('_pickle').Pickler(io.BytesIO()).memo)",
    "unpickler_memo": "type(__import__('_pickle').Unpickler(io.BytesIO()).memo)",
    "legacy_event_handler": (
        "(sys.setprofile(lambda *_: None), sys.setprofile(None), subclass_of_object('legacy_event_handler'))[-1]"
    ),
    "channel_id": "__import__('_interpchannels').ChannelID",
    "interpreter_buffer": "(__import__('_interpreters'), subclass_of_object('CrossInterpreterBufferView'))[-1]",
}


@starts_a_subprocess
@pytest.mark.parametrize(
    "builtin", BUILTINS_THAT_REFUSE_INSTANCES.values(), ids=BUILTINS_THAT_REFUSE_INSTANCES.keys()
)
def test_a_struct_over_a_builtin_that_refuses_instances_refuses_them_too(builtin: str) -> None:
    printed = printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
import copyreg
import csv
import io
import os
import pickle
import re
from collections.abc import Callable
from dataclasses import InitVar
from typing import NoReturn
from salix import Struct, from_mapping
def subclass_of_object(name: str) -> type:
    return next(cls for cls in object.__subclasses__() if cls.__name__ == name)
def leave(*lines: object) -> NoReturn:
    print(*lines, sep="\\n", flush=True)
    os._exit(0)
def refusal(make: Callable[[], object]) -> str | None:
    try:
        made.append(make())
    except (TypeError, pickle.UnpicklingError) as refused:
        return str(refused)
made: list[object] = []
try:
    Builtin = {builtin}
except (AttributeError, ImportError, StopIteration):
    leave("absent")
python_refusal = refusal(type("S", (Builtin,), {{}}))
if made:
    leave("instantiable")
class S(Struct, Builtin):
    x: int
class Reversed(Builtin, Struct):
    x: int
class Child(S):
    y: int
class ChildWithoutFields(S):
    pass
class WithInitVar(Struct, Builtin):
    x: int
    y: InitVar[int]
class WithInit(Struct, Builtin, frozen=False):
    x: int
    def __init__(self, x: int) -> None:
        self.x = x
class WithNew(Struct, Builtin, frozen=False):
    x: int
    def __new__(cls, x: int) -> object:
        return object.__new__(cls)
    def __init__(self, x: int) -> None:
        self.x = x
class Factory(Struct, Builtin):
    x: int
    @classmethod
    def make(cls) -> object:
        return object.__new__(cls)
class Empty(Struct, Builtin, frozen=True):
    pass
ways = {{
    "call": lambda: S(1),
    "reversed bases": lambda: Reversed(1),
    "child": lambda: Child(1, 2),
    "child without fields": lambda: ChildWithoutFields(1),
    "InitVar": lambda: WithInitVar(1, 2),
    "own __init__": lambda: WithInit(1),
    "own __new__": lambda: WithNew(1),
    "classmethod": Factory.make,
    "empty": Empty,
    "Struct.__new__": lambda: Struct.__new__(S),
    "from_mapping": lambda: from_mapping(S, {{"x": 1}}),
    "from_mapping with an InitVar": lambda: from_mapping(WithInitVar, {{"x": 1, "y": 2}}),
    "from_mapping with an own __init__": lambda: from_mapping(WithInit, {{"x": 1}}),
    "from_mapping with an own __new__": lambda: from_mapping(WithNew, {{"x": 1}}),
    "copyreg": lambda: copyreg.__newobj__(S),
    "unpickling": lambda: pickle.loads(b"\\x80\\x02c__main__\\nS\\n)\\x81."),
}}
refusals = {{name: refusal(make) for name, make in ways.items()}}
leave(
    python_refusal,
    refusals["call"],
    *(
        f"{{name}}: {{message}}"
        for name, message in refusals.items()
        if not re.search("^cannot create '|is not safe, use |doesn't have __new__$", str(message))
    ),
)
""").splitlines()

    if printed in (["absent"], ["instantiable"]):
        pytest.skip(f"this Python has no such type that refuses instances: {printed[0]}")

    assert printed == ["cannot create 'S' instances"] * 2
