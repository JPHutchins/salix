import copy
import gc
import sys
from collections.abc import Callable

import pytest
from platforms import (
    WITHOUT_CORE_DUMPS,
    printed_by_a_fresh_interpreter,
    starts_a_subprocess,
)

from salix import Struct

every_call = pytest.mark.parametrize("call", ("copy", "deepcopy", "default"))


@starts_a_subprocess
@pytest.mark.parametrize(
    ("route", "call"),
    (
        ("field", "deepcopy"),
        ("field", "default"),
        ("slot of a base", "deepcopy"),
        ("slot of a base", "default"),
        ("instance dictionary", "deepcopy"),
        ("args of an exception", "deepcopy"),
        ("hook on a base", "copy"),
        ("hook on a base", "deepcopy"),
        ("key of a base", "deepcopy"),
        ("key of a base", "default"),
        ("reduction", "copy"),
        ("reduction", "deepcopy"),
        ("reduction", "default"),
        ("copyreg", "deepcopy"),
        ("copyreg", "default"),
        ("memo", "deepcopy"),
        ("finalizer", "deepcopy"),
    ),
)
def test_a_copy_keeps_the_class_that_user_code_abandons(route: str, call: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
from abandoned_classes import print_whether_the_class_lived_on
print_whether_the_class_lived_on({route!r}, {call!r})
""", imports_test_helpers=True) == "True True"


@starts_a_subprocess
def test_a_default_that_changes_its_class_twice_is_copied_as_its_first_class() -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
from abandoned_classes import print_whether_a_default_that_changes_twice_is_copied_as_its_first_class
print_whether_a_default_that_changes_twice_is_copied_as_its_first_class()
""", imports_test_helpers=True) == "True [True] []"


@starts_a_subprocess
@every_call
def test_a_copy_keeps_the_class_that_any_comparison_in_a_table_abandons(call: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
from abandoned_classes import print_whether_the_class_lived_through_every_comparison
print_whether_the_class_lived_through_every_comparison({call!r})
""", imports_test_helpers=True) == "True True False"


@starts_a_subprocess
@pytest.mark.skipif(sys.version_info >= (3, 12), reason="an allocation collects garbage until 3.11")
@every_call
def test_a_copy_keeps_the_class_that_a_collection_abandons(call: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
from abandoned_classes import print_whether_the_class_lived_through_a_collection
print_whether_the_class_lived_through_a_collection({call!r})
""", imports_test_helpers=True) == "True"


class Current(Struct, frozen=False):
    first: object
    second: object


class Reordered(Struct, frozen=False):
    second: object
    first: object


class Wider(Struct, frozen=False):
    first: object
    second: object
    third: object


class Narrower(Struct, frozen=False):
    first: object


class Referenced(Struct, frozen=False, weakref=True):
    first: object
    second: object


class WithASlot:
    __slots__ = ("extra",)


class OnASlot(WithASlot, Struct, frozen=False):
    first: object
    second: object


class WithADictionary:
    pass


class OnADictionary(WithADictionary, Struct, frozen=False):
    first: object
    second: object


class Raised(Exception, Struct, frozen=False):
    first: object
    second: object


@pytest.mark.parametrize("successor", (Wider, Narrower, Referenced, OnASlot, OnADictionary, Raised))
@pytest.mark.parametrize("copier", (lambda instance: instance, copy.copy, copy.deepcopy))
def test_an_instance_only_changes_to_a_class_of_the_same_layout(
    successor: type[Struct], copier: Callable[[Struct], Struct]
) -> None:
    instance = copier(Current(1, 2))

    with pytest.raises(TypeError, match="layout differs"):
        instance.__class__ = successor

    assert type(instance) is Current


class ChangesEveryClass:
    def __deepcopy__(self, memo: dict[int, object]) -> str:
        for found in gc.get_objects():
            if type(found) is Current:
                object.__setattr__(found, "__class__", Reordered)

        return "copied"


@pytest.mark.parametrize("deepcopy", (copy.deepcopy, lambda instance: instance.__deepcopy__({})))
def test_a_deepcopy_goes_on_when_a_field_changes_the_class(deepcopy: Callable[[Struct], Struct]) -> None:
    original = Current(ChangesEveryClass(), [2])
    copied = deepcopy(original)

    assert type(original) is type(copied) is Reordered
    assert {copied.first, *copied.second} == {"copied", 2}


def test_a_deepcopy_that_is_refused_leaves_no_copy_in_the_memo() -> None:
    class Refuses:
        def __deepcopy__(self, memo: dict[int, object]) -> object:
            raise ValueError("refused")

    original = Current(ChangesEveryClass(), Refuses())
    memo: dict[int, object] = {}

    with pytest.raises(ValueError, match="refused"):
        original.__deepcopy__(memo)

    assert isinstance(original, Reordered)
    assert id(original) not in memo
