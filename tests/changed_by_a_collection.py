import gc
import sys
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple

from salix import Struct, from_mapping, replace, set_field

FREE_TUPLE_SIZES = range(1, 21)
MORE_THAN_A_FREE_TUPLE = [f"f{index}" for index in range(25)]
GROWN = {f"g{index}": index for index in range(5000)}


class Scenario(NamedTuple):
    read: Callable[[], Any]
    change: Callable[[], object]
    describe: Callable[[Any], object]


def outcomes(prepare: Callable[[], Scenario]) -> set[str]:
    return {
        outcome
        for allocates_first in (False, True)
        for outcome, _ in outcomes_until_too_few_collections(prepare, allocates_first)
    }


def outcomes_until_too_few_collections(
    prepare: Callable[[], Scenario], allocates_first: bool
) -> Iterator[tuple[str, bool]]:
    for chosen in range(1, 1000):
        outcome, changed = outcome_when_changed_at(prepare, allocates_first, chosen)

        yield outcome, changed

        if not changed:
            assert chosen > 1 + allocates_first or sys.version_info >= (3, 12), "no collection starts while reading"

            return

    raise AssertionError("the reading never ends")


def outcome_when_changed_at(prepare: Callable[[], Scenario], allocates_first: bool, chosen: int) -> tuple[str, bool]:
    collections = 0
    kept: list[object] = []

    def change_at_the_chosen_collection(phase: str, info: dict[str, int]) -> None:
        nonlocal collections

        if phase == "start":
            collections += 1

            if collections == chosen:
                scenario.change()
        else:
            kept.append(info)
            empty_the_free_lists(kept, 4)

    gc.collect()
    gc.freeze()
    scenario = prepare()
    empty_the_free_lists(kept, 200)
    threshold = gc.get_threshold()
    gc.callbacks.append(change_at_the_chosen_collection)
    gc.set_threshold(1, 1, 1)

    if allocates_first:
        kept.append([])

    try:
        result: object = scenario.read()
    except TypeError as refusal:
        result = refusal
    finally:
        gc.set_threshold(*threshold)
        gc.callbacks.remove(change_at_the_chosen_collection)
        gc.unfreeze()

    return (
        f"TypeError: {result}" if isinstance(result, TypeError) else str(scenario.describe(result)),
        collections >= chosen,
    )


def empty_the_free_lists(kept: list[object], count: int) -> None:
    for _ in range(count):
        kept.append({})
        kept.append([])

        for size in FREE_TUPLE_SIZES:
            kept.append((None,) * size)


def dict_given_to_an_own_init(change: str, base: type = object) -> Scenario:
    names = ["message", "exceptions", *MORE_THAN_A_FREE_TUPLE]
    owner = struct_class(
        "Owner",
        (Struct,) if base is object else (base, Struct),
        names,
        __init__=own_init(names),
    )
    values: dict[str, object] = {name: fresh(name) for name in names} | {"exceptions": [ValueError(1)]}

    return Scenario(
        lambda: from_mapping(owner, values),
        values.clear if change == "clear" else lambda: values.update(GROWN),
        lambda built: sorted({getattr(built, name) == "absent" for name in names}),
    )


def exception_whose_fields_are_deleted(how: str) -> Scenario:
    owner = struct_class("Many", (Exception, Struct), ["a", "b", "c"])
    source = owner("a", "b", "c")
    read: dict[str, Callable[[], BaseException]] = {
        "built": lambda: owner(fresh("a"), fresh("b"), fresh("c")),
        "mapped": lambda: from_mapping(owner, {name: fresh(name) for name in "abc"}),
        "replaced": lambda: replace(source, a=fresh("a")),
    }

    return Scenario(read[how], without(owner, "b"), lambda built: built.args)


def struct_class(name: str, bases: tuple[type, ...], fields: list[str], **body: object) -> Any:
    return type(Struct)(
        name,
        bases,
        {
            "__module__": __name__,
            "__annotations__": dict.fromkeys(fields, object),
            **body,
        },
        frozen=False,
    )


def own_init(names: list[str]) -> Callable[..., None]:
    def __init__(self: Struct, **given: object) -> None:
        for name in names:
            set_field(self, name, given.get(name, "absent"))

    return __init__


def without(owner: type, *names: str) -> Callable[[], None]:
    def change() -> None:
        for found in gc.get_objects():
            if type(found) is owner:
                for name in names:
                    if hasattr(found, name):
                        delattr(found, name)

    return change


def fresh(text: str) -> str:
    return "".join([text] * 2)[len(text) :]
