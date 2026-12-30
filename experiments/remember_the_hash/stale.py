import copy
import ctypes
import gc
import pickle
import sys
from collections.abc import Callable, Iterator
from typing import NamedTuple, TypeVar

import salix
from salix import Struct, from_mapping, replace, set_field

ctypes.CDLL(None).prctl(4, 0)

FOUND: list[object] = []
KEPT: list[object] = []
DESTRUCTOR = ctypes.PYFUNCTYPE(None, ctypes.c_void_p)
T = TypeVar("T")
Written = TypeVar("Written", bound=Struct)

capsule = ctypes.pythonapi.PyCapsule_New
capsule.argtypes = (ctypes.c_void_p, ctypes.c_char_p, DESTRUCTOR)
capsule.restype = ctypes.py_object


def values_of(instance: Struct) -> tuple[object, ...]:
    return tuple(getattr(instance, name, None) for name in instance.__struct_fields__)


def verdict(instance: object) -> str:
    return (
        "no struct"
        if not isinstance(instance, Struct)
        else "right"
        if hash(instance) == hash(values_of(instance))
        else "STALE"
    )


def hashed(instance: T) -> T:
    hash(instance)

    return instance


class Pair(Struct):
    first: object
    second: object = 0


class Reordered(Struct):
    second: object
    first: object = 0


class HashesAfterInit(Struct):
    first: object
    second: object = 0

    def __post_init__(self) -> None:
        set_field(hashed(self), "second", 1)


class HashesAfterInitAndAssigns(Struct):
    first: object
    second: object = 0

    def __post_init__(self) -> None:
        object.__setattr__(hashed(self), "second", 1)


class HashesInInit(Struct):
    first: object
    second: object = 0

    def __init__(self, first: object) -> None:
        set_field(self, "first", 0)
        object.__setattr__(hashed(self), "first", first)


class HashesInNew(Struct):
    first: object
    second: object = 5

    def __new__(cls, first: object) -> "HashesInNew":  # noqa: PYI034
        return hashed(super().__new__(cls))

    def __init__(self, first: object) -> None:
        set_field(self, "first", first)


class RaisedAfterNew(Exception, Struct):
    first: object
    second: object = 5

    def __new__(cls, *arguments: object) -> "RaisedAfterNew":  # noqa: PYI034
        made = super().__new__(cls, *arguments)
        set_field(made, "first", "by new")
        set_field(made, "second", "by new")

        return hashed(made)


class StoppedAfterNew(StopIteration, Struct):
    first: object
    second: object = 5

    def __new__(cls, *arguments: object) -> "StoppedAfterNew":  # noqa: PYI034
        made = super().__new__(cls, *arguments)
        set_field(made, "first", "by new")
        set_field(made, "second", "by new")

        return hashed(made)


class RaisedByInit(Exception, Struct):
    first: object
    second: object = 5

    def __init__(self, first: object) -> None:
        super().__init__(first)
        set_field(self, "first", "by init")
        hash(self)


class Failed(OSError, Struct):
    first: object
    second: object = 5

    def __init__(self, first: object, second: object = 5) -> None:
        super().__init__(first)
        set_field(self, "first", first)
        set_field(self, "second", second)
        hash(self)


class HashesItsHolder:
    def __deepcopy__(self, memo: dict[int, object]) -> str:
        FOUND.extend(hashed(value) for value in memo.values() if isinstance(value, Struct))

        return "copied"


class HashesEveryHolder:
    __hash__ = None  # type: ignore[assignment]

    def __deepcopy__(self, memo: dict[int, object]) -> object:
        FOUND.extend(hashed(value) for value in gc.get_objects() if type(value).__name__ == "Unfinished")

        return "copied" if FOUND else self


class Unfinished(Struct):
    first: object
    second: object = (HashesEveryHolder(),)
    third: object = 7


class RewritesTheNext(NamedTuple):
    holder: list[Struct]

    def __hash__(self) -> int:
        set_field(self.holder[0], "second", 99)

        return 0


class Holder:
    held: object


def written(instance: Written) -> Written:
    set_field(instance, "first", "changed")

    return instance


def changed(change: Callable[[Pair], object]) -> Pair:
    instance = hashed(Pair(1, 2))
    change(instance)

    return instance


def restored_after_a_hash() -> Pair:
    instance = hashed(object.__new__(Pair))
    instance.__setstate__((None, {"first": 5, "second": 6}))  # type: ignore[attr-defined]

    return instance


def rewritten_under_way() -> Pair:
    holder: list[Struct] = []
    instance = Pair(RewritesTheNext(holder), 1)
    holder.append(instance)

    return hashed(instance)


def verdict_at(address: int) -> Callable[[object], None]:
    return DESTRUCTOR(lambda _: FOUND.append(verdict(ctypes.cast(address, ctypes.py_object).value)))


def runs_when_released(destructor: Callable[[object], None]) -> object:
    KEPT.append(destructor)

    return capsule(1, None, destructor)


def cleared_by_the_collector() -> object:
    instance = Pair(1, 2)
    holder = Holder()
    set_field(instance, "second", holder)
    set_field(instance, "first", runs_when_released(verdict_at(id(instance))))
    holder.held = hashed(instance)
    del holder, instance
    gc.collect()

    return FOUND.pop() if FOUND else "not reached"


def deepcopied_and_hashed_under_way() -> object:
    copied = copy.deepcopy(Pair((HashesItsHolder(),), HashesItsHolder()))
    FOUND.clear()

    return copied


def filled_with_defaults_and_hashed_under_way() -> object:
    made = Unfinished(1)
    FOUND.clear()

    return made


def unpickled_as_its_own_key(key: Callable[[Struct], object]) -> object:
    entries: dict[object, int] = {}
    instance = Pair("kept", None)
    entries[key(instance)] = 1
    set_field(instance, "second", Entries(entries))

    return pickle.loads(pickle.dumps(instance, 4))


class Entries:
    def __init__(self, entries: dict[object, int]) -> None:
        self.entries = entries

    def __hash__(self) -> int:
        return 3


class Key(Struct):
    held: object


class TupleKey(NamedTuple):
    held: object


def key_unpickled_before_what_it_holds(key: Callable[[object], object]) -> str:
    loaded = unpickled_as_its_own_key(key)
    assert isinstance(loaded, Pair)
    assert isinstance(loaded.second, Entries)
    rebuilt = Pair(loaded.first, loaded.second)

    return "right" if hash(next(iter(loaded.second.entries))) == hash(key(rebuilt)) else "STALE"


def holder_of_a_changed_field(holder: Callable[[object], object]) -> str:
    inner = Pair(1, 2)
    outer = hashed(holder(inner))
    set_field(inner, "first", 5)

    return "right" if hash(outer) == hash(holder(Pair(5, 2))) else "STALE"


CASES: dict[str, Callable[[], object]] = {
    "set_field": lambda: changed(lambda it: set_field(it, "first", 5)),
    "object.__setattr__": lambda: changed(lambda it: object.__setattr__(it, "first", 5)),
    "object.__delattr__": lambda: changed(lambda it: object.__delattr__(it, "first")),
    "the field's descriptor": lambda: changed(lambda it: vars(Pair)["first"].__set__(it, 5)),
    "__setstate__ of a hashed, unset one": restored_after_a_hash,
    "__class__, to other field order": lambda: changed(
        lambda it: object.__setattr__(it, "__class__", Reordered)
    ),
    "__post_init__ hashes, then set_field": lambda: HashesAfterInit(1),
    "__post_init__ hashes, then object.__setattr__": lambda: HashesAfterInitAndAssigns(1),
    "__init__ hashes, then object.__setattr__": lambda: HashesInInit(5),
    "__new__ hashes the unset object": lambda: HashesInNew(5),
    "an exception's __new__ hashes": lambda: RaisedAfterNew(1, 2),
    "copy of an exception whose __init__ hashes": lambda: copy.copy(
        written(RaisedByInit(1))
    ),
    "replace of an exception whose __new__ hashes": lambda: replace(StoppedAfterNew(1, 2), first="changed"),
    "replace of an OSError whose __init__ hashes": lambda: replace(Failed(1, 2), first="changed"),
    "copy of an OSError whose __init__ hashes": lambda: copy.copy(
        written(Failed(1, 2))
    ),
    "a default's copy hashes the unfinished object": filled_with_defaults_and_hashed_under_way,
    "copy.copy of a hashed one": lambda: copy.copy(hashed(Pair(1, 2))),
    "copy.copy, then set_field": lambda: written(copy.copy(hashed(Pair(1, 2)))),
    "replace of a hashed one": lambda: replace(hashed(Pair(1, 2)), first=5),
    "from_mapping, __post_init__ hashes": lambda: from_mapping(HashesAfterInitAndAssigns, {"first": 1}),
    "copy.deepcopy of a hashed one": lambda: copy.deepcopy(hashed(Pair((1, Pair(1)), 2))),
    "deepcopy, a field hashes the copy": deepcopied_and_hashed_under_way,
    "pickle of a hashed one": lambda: pickle.loads(pickle.dumps(hashed(Pair(1, 2)))),
    "unpickled as a key inside itself": lambda: unpickled_as_its_own_key(lambda it: it),
    "a field's __hash__ rewrites the next": rewritten_under_way,
    "cleared by the collector": cleared_by_the_collector,
    "Struct holds a Struct that set_field changes": lambda: holder_of_a_changed_field(Key),
    "NamedTuple holds a Struct that set_field changes": lambda: holder_of_a_changed_field(TupleKey),
    "Struct key unpickled before what it holds": lambda: key_unpickled_before_what_it_holds(Key),
    "NamedTuple key unpickled before what it holds": lambda: key_unpickled_before_what_it_holds(TupleKey),
}


def answers() -> Iterator[tuple[str, str]]:
    for name, case in CASES.items():
        try:
            found = case()
            yield name, found if isinstance(found, str) else verdict(found)
        except Exception as error:  # noqa: BLE001
            yield name, f"{type(error).__name__}: {error}"


if __name__ == "__main__":
    assert salix.__file__ is not None and salix.__file__.startswith(sys.argv[1])
    print(sys.version.split()[0], sys.argv[1].split("/")[-2])
    print("\n".join(f"  {name:52} {answer}" for name, answer in answers()))
