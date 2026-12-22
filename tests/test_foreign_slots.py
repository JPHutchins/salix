import copy
import struct
import sys
import weakref
from collections.abc import Callable
from typing import NamedTuple

import pytest
from platforms import printed_by_a_fresh_interpreter, starts_a_subprocess

from salix import Struct, replace

WEAKREF_LIST_OFFSET = type(
    "Referenced", (Struct,), {"__annotations__": {"x": int}}, weakref=True
).__weakrefoffset__
WITHOUT_CORE_DUMPS = """
import copy
import ctypes
import sys
import salix
if sys.platform != "win32":
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
if sys.platform == "linux":
    PR_SET_DUMPABLE = 4
    ctypes.CDLL(None).prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)
class Foreign:
    __slots__ = tuple("abcdefgh")
"""


class Foreign:
    __slots__ = tuple("abcdefgh")


class Node(Struct):
    a: int
    b: int
    c: int
    d: int
    e: int
    name: str


class Common:
    __slots__ = ()


class Sibling(Common):
    __slots__ = ("p",)


class Shared:
    __slots__ = ("shared",)


class Planted:
    def __set_name__(self, owner: type, name: str) -> None:
        setattr(owner, name, Foreign.h)


class Case(NamedTuple):
    body: dict[str, object]
    bases: tuple[type, ...] = ()
    struct_base_attribute: object = None


copies_a_struct = pytest.mark.parametrize(
    "duplicate",
    [copy.copy, copy.deepcopy, lambda original: replace(original, x=original.x)],
    ids=["copy", "deepcopy", "replace"],
)

every_operation = pytest.mark.parametrize(
    "operation",
    ["copy.copy(original)", "copy.deepcopy(original)", "salix.replace(original, x=1)"],
)


@copies_a_struct
@pytest.mark.parametrize(
    "case",
    [
        pytest.param(Case({"key": Node.name}), id="another_struct"),
        pytest.param(Case({"key": Foreign.h}), id="plain_class"),
        pytest.param(Case({"key": Sibling.p}, (Common,)), id="sibling_of_a_base"),
        pytest.param(Case({"key": range.step}), id="range"),
        pytest.param(Case({"key": slice.start}), id="slice"),
        pytest.param(Case({"key": Planted()}), id="set_name"),
        pytest.param(Case({}, (type("Carrier", (), {"__slots__": (), "key": Foreign.h}),)), id="plain_base"),
        pytest.param(
            Case({}, (type("Rebuilt", (), {**vars(Foreign), "__slots__": ()}),)),
            id="base_rebuilt_from_another_dict",
        ),
        pytest.param(Case({}, struct_base_attribute=Foreign.h), id="struct_base"),
    ],
)
def test_a_slot_of_another_class_is_not_a_slot_of_the_instance(
    case: Case, duplicate: Callable[[Struct], Struct]
) -> None:
    base = type("Base", (Struct,), {}, frozen=True)
    base.key = case.struct_base_attribute
    empty = type("Empty", (base, *case.bases), dict(case.body), frozen=True)

    assert empty() is empty()

    fielded = type("Fielded", (base, *case.bases), {"__annotations__": {"x": list}, **case.body})
    original = fielded([1])

    assert duplicate(original) == original


@starts_a_subprocess
@pytest.mark.skipif(WEAKREF_LIST_OFFSET <= 0, reason="the weakref list is outside the instance from 3.12")
@every_operation
def test_a_foreign_slot_over_the_weakref_list_leaves_the_copy_without_weakrefs(operation: str) -> None:
    position = (WEAKREF_LIST_OFFSET - object.__basicsize__) // struct.calcsize("P")

    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
import os
import weakref
class Referenced(salix.Struct, weakref=True):
    x: int
    key = vars(Foreign)["abcdefgh"[{position}]]
original = Referenced(1)
reference = weakref.ref(original)
copied = {operation}
if weakref.getweakrefcount(copied) != 0:
    os._exit(1)
del copied
print(reference() is original)
del original
print(reference() is None)
""").split() == ["True", "True"]


@copies_a_struct
@pytest.mark.parametrize("position", range(3), ids=["traceback", "context", "cause"])
def test_a_foreign_slot_over_exception_state_leaves_the_copy_without_it(
    position: int, duplicate: Callable[[Struct], Struct]
) -> None:
    traceback_position = 3 if sys.version_info >= (3, 11) else 2

    class Failure(Exception, Struct, frozen=False):
        x: int
        key = vars(Foreign)["abcdefgh"[traceback_position + position]]

    original = Failure(1)

    with pytest.raises(Failure):
        try:
            raise KeyError
        except KeyError as cause:
            raise original from cause

    copied = duplicate(original)

    assert original.__traceback__ is not None
    assert original.__context__ is original.__cause__ is not None
    assert (copied.__traceback__, copied.__context__, copied.__cause__) == (None, None, None)


@starts_a_subprocess
@every_operation
def test_a_foreign_slot_over_an_exceptions_suppress_context_is_not_read(operation: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
class Failure(Exception, salix.Struct, frozen=False):
    x: int
    key = vars(Foreign)["g" if sys.version_info >= (3, 11) else "f"]
original = Failure(1)
original.__suppress_context__ = True
print({operation}.x)
""") == "1"


@starts_a_subprocess
@pytest.mark.parametrize("operation", ["copy.copy", "copy.deepcopy"])
def test_foreign_slots_do_not_hide_the_storage_of_a_builtin_base(operation: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
Buffer = type(salix.Struct)(
    "Buffer",
    (salix.Struct, bytearray),
    {{"__annotations__": {{"x": int}}, **{{f"key_{{index}}": Foreign.a for index in range(6)}}}},
    frozen=False,
)
Buffer.__module__ = "__main__"
original = Buffer()
original.extend(b"abc")
print(bytes({operation}(original)))
""") == "b'abc'"


@copies_a_struct
@pytest.mark.parametrize("name", ["foreign", "second_name"])
def test_a_slot_with_two_descriptors_is_copied_once(name: str, duplicate: Callable[[Struct], Struct]) -> None:
    owner = type("Owner", (), {"__slots__": ("shared",)})
    owner.second_name = owner.shared if name == "second_name" else Shared.shared

    class Holder(Struct, owner, frozen=False):
        x: list

    original = Holder([1])
    original.shared = original.x
    copied = duplicate(original)

    assert copied.shared == [1]
    assert copied.shared is copied.x


@copies_a_struct
@pytest.mark.parametrize("change", ["renamed", "deleted", "property"])
def test_a_slot_is_copied_whatever_became_of_its_descriptor(
    change: str, duplicate: Callable[[Struct], Struct]
) -> None:
    owner = type("Owner", (), {"__slots__": ("value",)})
    slot = owner.value

    match change:
        case "renamed":
            del owner.value
            owner.renamed = slot
        case "deleted":
            del owner.value
        case "property":
            owner.value = property(slot.__get__)

    class Holder(Struct, owner, frozen=False):
        x: int

    original = Holder(1)
    slot.__set__(original, [2])

    assert slot.__get__(duplicate(original)) == [2]


def test_a_deepcopy_refuses_an_uncopyable_value_in_a_slot_without_a_descriptor() -> None:
    owner = type("Owner", (), {"__slots__": ("value",)})
    slot = owner.value
    del owner.value

    class Holder(Struct, owner, frozen=False):
        x: int

    original = Holder(1)
    slot.__set__(original, sys._getframe())

    with pytest.raises(TypeError, match="cannot pickle 'frame' object"):
        copy.deepcopy(original)


@copies_a_struct
def test_every_slot_of_plain_bases_is_copied(duplicate: Callable[[Struct], Struct]) -> None:
    class Inner:
        __slots__ = ("__dict__", "__weakref__", "p")

    class Outer(Inner):
        __slots__ = ("p", "q")

    class Holder(Struct, Outer, frozen=False):
        x: int

    original = Holder(1)
    original.p, original.q, original.free = "outer", "q", "free"
    Inner.p.__set__(original, "inner")
    reference = weakref.ref(original)
    copied = duplicate(original)

    assert reference() is original
    assert (copied.p, copied.q, copied.free, Inner.p.__get__(copied)) == ("outer", "q", "free", "inner")
    assert copied.__dict__ is not original.__dict__
    assert weakref.getweakrefcount(copied) == 0


@copies_a_struct
def test_a_struct_rebuilt_from_another_ones_dict_copies_its_own_slots(
    duplicate: Callable[[Struct], Struct],
) -> None:
    class Holder(Struct, Shared, frozen=False):
        x: list

    rebuilt = type(Holder)("Rebuilt", (Struct, Shared), dict(vars(Holder)), frozen=False)
    original = rebuilt([1])
    original.shared = original.x
    copied = duplicate(original)

    assert type(copied) is rebuilt
    assert copied.x == [1]
    assert copied.shared is copied.x


@copies_a_struct
def test_a_slot_of_a_base_that_the_mro_leaves_out_is_copied(duplicate: Callable[[Struct], Struct]) -> None:
    class Omitting(type(Struct)):
        def mro(cls) -> list[type]:
            return [entry for entry in super().mro() if entry is not Shared]

    class Reaching(Struct, Shared, frozen=False):
        x: int

    class Holder(Struct, Shared, metaclass=Omitting, frozen=False):
        x: int

    original = Reaching(1)
    original.shared = "kept"
    original.__class__ = Holder
    copied = duplicate(original)

    assert type(copied) is Holder

    copied.__class__ = Reaching

    assert copied.shared == "kept"
