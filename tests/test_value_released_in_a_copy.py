import copy
import copyreg
import gc
from collections.abc import Callable

import pytest
from platforms import (
    WITHOUT_CORE_DUMPS,
    printed_by_a_fresh_interpreter,
    starts_a_subprocess,
)

from salix import Struct

DEEP = ("__deepcopy__", "copy.deepcopy")


@starts_a_subprocess
@pytest.mark.parametrize(
    ("route", "call"),
    [
        (route, call)
        for route, calls in {
            "hash of a metaclass": (*DEEP, "default"),
            "dispatch of a list": (*DEEP, "default"),
            "dispatch of a bytearray": (*DEEP, "default"),
            "dispatch of a Struct": (*DEEP, "default"),
            "dispatch of a class that changes": (*DEEP, "default"),
            "memo of a list": DEEP,
            "memo of a class": DEEP,
            "replaced deepcopy": ("__deepcopy__",),
            "list": ("default",),
            "set": ("default",),
            "key of a dict": ("default",),
            "entry of a dict": ("default",),
            "base replaced before __copy__": ("__copy__", "copy.copy"),
            "base replaced before __deepcopy__": (*DEEP, "default"),
        }.items()
        for call in calls
    ],
)
def test_a_copy_keeps_what_user_code_releases_during_a_lookup(route: str, call: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
from released_values import print_whether_the_value_was_kept
print_whether_the_value_was_kept({route!r}, {call!r})
""", imports_test_helpers=True) == "True"


class ChangesTheClass:
    def __get__(self, instance: object, owner: type | None = None) -> object:
        for found in gc.get_objects():
            if type(found) is Original:
                object.__setattr__(found, "__class__", Changed)
        raise AttributeError("changed")


class WithHooks:
    __slots__ = ()
    __copy__ = ChangesTheClass()
    __deepcopy__ = ChangesTheClass()


class Original(Struct, WithHooks, frozen=False):  # type: ignore[misc]
    first: object


class Changed(Struct, WithHooks, frozen=False):  # type: ignore[misc]
    first: object


@pytest.mark.parametrize("copier", (lambda original: original.__copy__(), lambda original: original.__deepcopy__({})))
def test_a_copy_looks_up_the_copier_of_the_class_it_began_with(
    copier: Callable[[Original], object], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(copyreg.dispatch_table, Original, lambda _: (str, ("original",)))
    monkeypatch.setitem(copyreg.dispatch_table, Changed, lambda _: (str, ("changed",)))
    original = Original(1)

    assert copier(original) == "original"
    assert isinstance(original, Changed)


class ChangesTheClassWhenCompared:
    def __hash__(self) -> int:
        return hash("__copy__")

    def __eq__(self, other: object) -> bool:
        for found in gc.get_objects():
            if type(found).__name__ == "Before":
                object.__setattr__(found, "__class__", found.first)

        return False


class WithAClassmethod:
    __slots__ = ()
    __copy__ = classmethod(lambda cls, _: cls)


@pytest.mark.filterwarnings("ignore:non-string key:RuntimeWarning")
def test_a_copy_calls_a_classmethod_hook_with_the_class_it_began_with() -> None:
    colliding = type("Colliding", (), {"__slots__": (), ChangesTheClassWhenCompared(): None})  # type: ignore[dict-item]

    class Before(Struct, colliding, WithAClassmethod, frozen=False):  # type: ignore[misc, valid-type]
        first: object

    class After(Struct, colliding, WithAClassmethod, frozen=False):  # type: ignore[misc, valid-type]
        first: object

    original = Before(After)

    assert original.__copy__() is Before
    assert type(original) is After


class ChangesTheImpostor:
    def __get__(self, instance: object, owner: type | None = None) -> object:
        object.__setattr__(instance, "__class__", ChangedImpostor)
        raise AttributeError("changed")


class OriginalImpostor(Struct.__mro__[1], list[object]):  # type: ignore[misc, name-defined]
    __reduce_ex__ = ChangesTheImpostor()  # type: ignore[assignment]
    __reduce__ = None  # type: ignore[assignment]


class ChangedImpostor(Struct.__mro__[1], list[object]):  # type: ignore[misc, name-defined]
    __reduce__ = None  # type: ignore[assignment]


@pytest.mark.parametrize("copier", (lambda original: original.__copy__(), lambda original: original.__deepcopy__({})))
def test_a_refused_copy_names_the_class_it_began_with(copier: Callable[[OriginalImpostor], object]) -> None:
    with pytest.raises(copy.Error, match="OriginalImpostor"):
        copier(OriginalImpostor())
