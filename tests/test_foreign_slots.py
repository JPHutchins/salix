import copy
import struct
import sys
import weakref
from collections.abc import Callable
from typing import NamedTuple

import pytest
from platforms import (
    WITHOUT_CORE_DUMPS,
    printed_by_a_fresh_interpreter,
    starts_a_subprocess,
)

from salix import Struct, replace

WEAKREF_LIST_OFFSET = type(
    "Referenced", (Struct,), {"__annotations__": {"x": int}}, weakref=True
).__weakrefoffset__
WITH_FOREIGN_SLOTS = f"""{WITHOUT_CORE_DUMPS}
import copy
import salix
class Foreign:
    __slots__ = tuple("abcdefgh")
"""

WITH_COMPILED_TYPES = f"""{WITHOUT_CORE_DUMPS}
import salix
class Member(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_char_p),
        ("type", ctypes.c_int),
        ("offset", ctypes.c_ssize_t),
        ("flags", ctypes.c_int),
        ("doc", ctypes.c_char_p),
    ]
class Slot(ctypes.Structure):
    _fields_ = [("slot", ctypes.c_int), ("pointer", ctypes.c_void_p)]
class Specification(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_char_p),
        ("basicsize", ctypes.c_int),
        ("itemsize", ctypes.c_int),
        ("flags", ctypes.c_uint),
        ("slots", ctypes.POINTER(Slot)),
    ]
T_OBJECT_EX, T_PYSSIZET, READONLY, PY_TP_MEMBERS, PY_TPFLAGS_BASETYPE = 16, 19, 1, 72, 1 << 10
type_from_specification = ctypes.pythonapi.PyType_FromSpecWithBases
type_from_specification.argtypes = [ctypes.POINTER(Specification), ctypes.py_object]
type_from_specification.restype = ctypes.py_object
kept_alive = []
def member(name: str, position: int) -> Member:
    offset = object.__basicsize__ + position * ctypes.sizeof(ctypes.c_void_p)
    return (
        Member(name.encode(), T_PYSSIZET, offset, READONLY) if name.endswith("offset__") else
        Member(name.encode(), T_OBJECT_EX, offset)
    )
def compiled_type(base: type, words: int, **positions: int) -> type:
    members = (Member * (len(positions) + 1))(*map(member, positions, positions.values()))
    slots = (Slot * 2)(Slot(PY_TP_MEMBERS, ctypes.cast(members, ctypes.c_void_p)))
    kept_alive.extend((members, slots, Specification(
        b"compiled.Compiled",
        object.__basicsize__ + words * ctypes.sizeof(ctypes.c_void_p),
        0,
        PY_TPFLAGS_BASETYPE,
        slots,
    )))
    return type_from_specification(kept_alive[-1], (base,))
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
    __slots__ = tuple("pqrstuvw")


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
        pytest.param(Case({"key": Sibling.w}, (Common,)), id="sibling_of_a_base"),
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

    assert printed_by_a_fresh_interpreter(f"""{WITH_FOREIGN_SLOTS}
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


@starts_a_subprocess
@every_operation
@pytest.mark.parametrize("bases", ["Compiled, salix.Struct", "salix.Struct, Compiled"])
@pytest.mark.parametrize(
    "compiled",
    [
        """compiled_type(
            object, 2, __dictoffset__=0, __weaklistoffset__=1, __dict__=0, __weakref__=1
        )""",
        """compiled_type(
            compiled_type(object, 2, __dictoffset__=0, __weaklistoffset__=1, __dict__=0, __weakref__=1),
            4, __dictoffset__=2, __weaklistoffset__=3, __dict__=2, __weakref__=3
        )""",
        """compiled_type(
            compiled_type(object, 2, __dict__=0, __weakref__=1), 2, __dictoffset__=0, __weaklistoffset__=1
        )""",
    ],
    ids=["one_class", "each_class_its_own", "offset_set_by_the_derived_class"],
)
def test_a_base_that_lists_its_weakref_list_as_a_slot_leaves_the_copy_without_weakrefs(
    compiled: str, bases: str, operation: str
) -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITH_COMPILED_TYPES}
import copy
import os
import weakref
Compiled = {compiled}
class Holder({bases}, frozen=False):
    x: int
original = Holder(1)
original.free = [2]
reference = weakref.ref(original)
copied = {operation}
print(copied.x, copied.free, weakref.getweakrefcount(copied), flush=True)
if weakref.ref(copied)() is not copied:
    os._exit(1)
copied.added = 3
print(hasattr(original, "added"))
del copied
print(reference() is original)
del original
print(reference() is None)
""").splitlines() == ["1 [2] 0", "False", "True", "True"]


@starts_a_subprocess
def test_a_frozen_struct_without_fields_over_a_base_that_lists_its_dict_as_a_slot_is_no_singleton() -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITH_COMPILED_TYPES}
class Empty(compiled_type(object, 1, __dictoffset__=0, __dict__=0), salix.Struct, frozen=True):
    pass
print(Empty() is Empty())
""") == "False"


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
    assert printed_by_a_fresh_interpreter(f"""{WITH_FOREIGN_SLOTS}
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
    assert printed_by_a_fresh_interpreter(f"""{WITH_FOREIGN_SLOTS}
Buffer = type(salix.Struct)(
    "Buffer",
    (salix.Struct, bytearray),
    {{
        "__annotations__": {{"x": int}},
        "__new__": lambda cls, *args: bytearray.__new__(cls, *args),
        **{{f"key_{{index}}": Foreign.a for index in range(6)}},
    }},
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
