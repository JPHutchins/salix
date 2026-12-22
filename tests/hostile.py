import gc
from collections.abc import Callable, Iterable, Iterator
from typing import TypeVar

T = TypeVar("T")


class Interrupted(BaseException):
    pass


class Sequence:
    def __init__(self, *values: object) -> None:
        self.values = values

    def __getitem__(self, index: int) -> object:
        return self.values[index]


class DerivedTuple(tuple[object, ...]):
    __slots__ = ()

    def __iter__(self) -> Iterator[str]:
        return iter(("derived",))


class DerivedList(list[object]):
    def __iter__(self) -> Iterator[str]:
        return iter(("derived",))


class RefusesALengthHint:
    def __iter__(self) -> Iterator[int]:
        return iter((1, 2))

    def __length_hint__(self) -> int:
        raise RuntimeError("the length hint was asked for")


class StopsInIter:
    def __iter__(self) -> Iterator[object]:
        raise StopIteration("from __iter__")


class FailsInNext:
    def __init__(self, error: BaseException) -> None:
        self.error = error
        self.left = 2

    def __iter__(self) -> "FailsInNext":
        return self

    def __next__(self) -> int:
        if self.left == 0:
            raise self.error

        self.left -= 1

        return self.left


class FailsToHash:
    def __hash__(self) -> int:
        raise ValueError("the hash fails")


class FailsToCompare:
    def __init__(self, equal_hash: object) -> None:
        self.equal_hash = equal_hash

    def __hash__(self) -> int:
        return hash(self.equal_hash)

    def __eq__(self, other: object) -> bool:
        raise ValueError("the comparison fails")


class Disruptive:
    def __init__(self, index: int, disrupt: Callable[["Disruptive"], None]) -> None:
        self.index = index
        self.disrupt = disrupt

    def __hash__(self) -> int:
        self.disrupt(self)

        return 0

    def __eq__(self, other: object) -> bool:
        self.disrupt(self)

        return isinstance(other, Disruptive) and self.index == other.index


def yields_then_fails() -> Iterator[object]:
    yield 1
    raise KeyError("from a generator")


def outcome(run: Callable[[], T]) -> T | tuple[type[BaseException], str]:
    try:
        return run()
    except BaseException as error:  # noqa: BLE001
        return type(error), str(error)


def holders(item: object, kind: type[T]) -> list[T]:
    return [holder for holder in gc.get_referrers(item) if type(holder) is kind]


ITERABLES: dict[str, Callable[[], Iterable[object]]] = {
    "empty": lambda: (),
    "a tuple": lambda: (1, 2),
    "a list": lambda: [1, 2],
    "a set": lambda: {1, 2},
    "a string": lambda: "ab",
    "a dict": lambda: {"a": 1},
    "a generator": lambda: (value for value in (1, 2)),
    "a sequence": lambda: Sequence(1, 2),  # type: ignore[dict-item, return-value]
    "a derived tuple": lambda: DerivedTuple((1, 2)),
    "a derived list": lambda: DerivedList((1, 2)),
    "no length hint": RefusesALengthHint,
    "not iterable": lambda: 3,  # type: ignore[dict-item, return-value]
    "None": lambda: None,  # type: ignore[dict-item, return-value]
    "StopIteration from __iter__": StopsInIter,
    "StopIteration from __next__": lambda: FailsInNext(StopIteration("ends")),
    "an error from __next__": lambda: FailsInNext(ValueError("fails")),
    "an interrupt from __next__": lambda: FailsInNext(Interrupted("stops")),
    "an error from a generator": yields_then_fails,
}
