import copy
import copyreg
import gc
import sys
from collections import OrderedDict  # noqa: F401
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple

import salix
from salix import Struct, from_mapping, replace, set_field, to_dict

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


def dict_given_to_an_own_init(
    change: str, base: type = object, kind: type[dict[str, object]] = dict
) -> Scenario:
    names = ["message", "exceptions", *MORE_THAN_A_FREE_TUPLE]
    owner = struct_class(
        "Owner",
        (Struct,) if base is object else (base, Struct),
        names,
        __init__=own_init(names),
    )
    values = kind({name: fresh(name) for name in names} | {"exceptions": [ValueError(1)]})

    return Scenario(
        lambda: from_mapping(owner, values),
        values.clear if change == "clear" else lambda: values.update(GROWN),
        lambda built: sorted({getattr(built, name) == "absent" for name in names}),
    )


def group_whose_own_init_compares(change: str, kind: type[dict[str, object]] = dict) -> Scenario:
    names = ["message", "exceptions", *MORE_THAN_A_FREE_TUPLE]

    def __init__(self: Any, **given: object) -> None:
        self.message = str(sorted(name for name in names if getattr(self, name) != given.get(name, "absent")))

    owner = struct_class(
        "Owner",
        (sys.modules["builtins"].ExceptionGroup, Struct),
        names,
        __init__=__init__,
        **(dict.fromkeys(names, "absent") | {"exceptions": ()}),
    )
    values = kind({name: fresh(name) for name in names} | {"exceptions": (ValueError(1),)})

    def clear() -> None:
        kept = values["exceptions"]
        values.clear()
        values["exceptions"] = kept

    return Scenario(
        lambda: from_mapping(owner, values),
        clear if change == "clear" else lambda: values.update(dict.fromkeys(MORE_THAN_A_FREE_TUPLE, "new")),
        lambda built: built.message,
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


def exception_whose_unfinished_args_are_visible() -> Scenario:
    given = [fresh(name) for name in "abcd"]
    owner = struct_class("Many", (Exception, Struct), ["a", "b", "c", "d"])
    delete = without(owner, "c")
    unfinished: list[object] = []

    def find_unfinished(phase: str, info: dict[str, int]) -> None:
        unfinished.extend(
            readable
            for found in gc.get_objects()
            if type(found) is tuple
            for readable in [gc.get_referents(found)]
            if len(readable) < len(found) and any(value is given[0] for value in readable)
        )

    def change() -> None:
        delete()
        gc.callbacks.append(find_unfinished)

    def describe(built: BaseException) -> object:
        if find_unfinished in gc.callbacks:
            gc.callbacks.remove(find_unfinished)

        return built.args, unfinished

    return Scenario(lambda: owner(*given), change, describe)


def group_whose_list_is_cleared(how: str) -> Scenario:
    owner = group_class()
    given = errors()
    source = owner("m", [ValueError(1)])
    read: dict[str, Callable[[], object]] = {
        "built": lambda: owner(message="m", exceptions=given),
        "mapped": lambda: from_mapping(owner, {"message": "m", "exceptions": given}),
        "replaced": lambda: replace(source, exceptions=given),
    }

    return Scenario(read[how], given.clear, lambda built: len(super(owner, built).exceptions))


def group_whose_first_field_is_deleted() -> Scenario:
    owner = struct_class(
        "Group",
        (sys.modules["builtins"].ExceptionGroup, Struct),
        ["title", "exceptions", "extra"],
        extra=CopiedInPython(),
    )

    return Scenario(
        lambda: owner(title="given", exceptions=[ValueError(1)]),
        without(owner, "title"),
        lambda built: built.message,
    )


def group_whose_message_is_replaced() -> Scenario:
    owner = group_class()
    source = owner("m", [ValueError(1)])
    source.message = Listed(["before"])

    def change() -> None:
        for found in gc.get_objects():
            if type(found) is owner:
                found.message = "after"

    return Scenario(
        lambda: replace(source, exceptions=[ValueError(2)]),
        change,
        str,
    )


def group_whose_field_from_a_hook_is_replaced(field: str) -> Scenario:
    def __post_init__(self: Any) -> None:
        setattr(self, field, Listed([ValueError("before")]))

    owner = group_class(__post_init__=__post_init__)

    def change() -> None:
        for found in gc.get_objects():
            if type(found) is owner:
                setattr(found, field, Listed([ValueError("after")]))

    return Scenario(
        lambda: owner(message="m", exceptions=[ValueError(1)]),
        change,
        lambda built: built.args[["message", "exceptions"].index(field)],
    )


def group_whose_kept_exceptions_are_replaced() -> Scenario:
    owner = struct_class(
        "Group",
        (sys.modules["builtins"].ExceptionGroup, Struct),
        ["message", "extra", "exceptions"],
    )
    source = owner("m", 1, [ValueError("source")])
    source.exceptions = Listed([ValueError("before")])

    def change() -> None:
        for found in gc.get_objects():
            if type(found) is owner:
                found.exceptions = Listed([ValueError("after")])

    return Scenario(lambda: replace(source, message="n"), change, lambda built: built.args)


def instance_whose_dict_changes(how: str, change: str) -> Scenario:
    class Open:
        pass

    source = struct_class("Carries", (Open, Struct), ["a"])(1)
    source.first, source.second = fresh("first"), fresh("second")
    read: dict[str, Callable[[], object]] = {
        "replace": lambda: replace(source, a=2),
        "copy": lambda: copy.copy(source),
        "deepcopy": lambda: copy.deepcopy(source),
    }

    return Scenario(
        read[how],
        source.__dict__.clear if change == "clear" else lambda: source.__dict__.update(GROWN),
        lambda built: [
            *sorted({*vars(built)} - GROWN.keys()),
            str(len(GROWN.keys() & vars(built))),
        ],
    )


def list_returned_by_reduce(how: str) -> Scenario:
    reduced = [copyreg.__newobj__, (Listed,), None, iter([1, 2])]

    source = struct_class("Reduced", (Struct,), ["a"], __reduce_ex__=lambda self, protocol: reduced)(1)
    read: dict[str, Callable[[], object]] = {
        "copy": lambda: copy.copy(source),
        "deepcopy": lambda: copy.deepcopy(source),
    }

    return Scenario(read[how], reduced.clear, str)


def default_dict_that_changes(change: str) -> Scenario:
    owner = struct_class("Defaulted", (Struct,), ["a"], a={str(index): index for index in range(30)})
    default = owner.__struct_defaults__[0]

    return Scenario(
        owner,
        default.clear if change == "clear" else lambda: default.update(GROWN),
        lambda built: (len(built.a), len([*built.a])),
    )


def default_list_that_changes(change: str, kind: type[list[object]] = list) -> Scenario:
    owner = struct_class("Defaulted", (Struct,), ["a"], a=kind(range(30)))
    default = owner.__struct_defaults__[0]

    return Scenario(
        owner,
        default.clear if change == "clear" else lambda: default.extend(GROWN),
        lambda built: len([*built.a]),
    )


def default_dict_that_looks_empty(change: str) -> Scenario:
    owner = struct_class("Defaulted", (Struct,), ["a"], a=DictThatLooksEmpty())
    default = owner.__struct_defaults__[0]
    default.update({str(index): index for index in range(30)})

    return Scenario(
        owner,
        default.clear if change == "clear" else lambda: default.update(GROWN),
        lambda built: [(len(copied), len([*copied])) for copied in built.a.given],
    )


def default_struct_whose_fields_are_deleted(*, frozen: bool) -> Scenario:
    values = {"a": {1}, "b": {2}, "c": {3}}
    inner = struct_class("Inner", (Struct,), [*values], frozen=frozen)
    owner = struct_class("Defaulted", (Struct,), ["a"], a=inner(**values))

    def change() -> None:
        for found in gc.get_objects():
            if type(found) is inner:
                for name in values:
                    if hasattr(found, name):
                        vars(inner)[name].__delete__(found)

    return Scenario(
        owner,
        change,
        lambda built: [name for name, value in values.items() if getattr(built.a, name, value) != value],
    )


def instance_whose_class_is_freed(how: str) -> Scenario:
    fields = [f"f{index}" for index in range(20)]
    owners = [struct_class("Point", (Struct,), fields)]
    later = struct_class("Point", (Struct,), fields)
    source = owners[0](*range(20))
    read: dict[str, Callable[[], object]] = {
        "replace": lambda: replace(source, f0=0),
        "fields": lambda: salix.fields(source),
        "to_dict": lambda: to_dict(source),
    }

    def change() -> None:
        object.__setattr__(source, "__class__", later)
        owners.clear()

    return Scenario(
        read[how],
        change,
        lambda read: [field.name for field in read] if how == "fields" else read,
    )


def class_body_that_changes(part: str, change: str) -> Scenario:
    names = [f"f{index}" for index in range(20)]
    annotations: dict[str, object] = dict.fromkeys(names, object)
    namespace: dict[str, Any] = {
        "__module__": __name__,
        "__annotations__": annotations,
        "__slots__": Listed(names) if change == "freed" else [*names],
        **dict.fromkeys(names, 1),
    }

    def clear_the_slots() -> None:
        namespace["__slots__"].clear()

    changed: dict[str, Callable[[], object]] = {
        "annotations clear": annotations.clear,
        "annotations grow": lambda: annotations.update(dict.fromkeys(GROWN, object)),
        "namespace grow": lambda: namespace.update(GROWN),
        "slots clear": clear_the_slots,
        "slots freed": lambda: namespace.pop("__slots__", None),
    }

    return Scenario(
        lambda: type(Struct)("Made", (Struct,), namespace),
        changed[f"{part} {change}"],
        lambda built: (len(built.__match_args__), len(GROWN.keys() & vars(built)), len(built.__struct_defaults__)),
    )


def class_body_whose_only_slot_name_is_freed() -> Scenario:
    namespace: dict[str, object] = {
        "__module__": __name__,
        "__annotations__": {"f0": object},
        "__slots__": fresh("f0"),
    }

    return Scenario(
        lambda: type(Struct)("Made", (Struct,), namespace),
        lambda: namespace.pop("__slots__", None),
        lambda built: built.__match_args__,
    )


def group_class(**body: object) -> Any:
    return struct_class(
        "Group",
        (sys.modules["builtins"].ExceptionGroup, Struct),
        ["message", "exceptions"],
        **body,
    )


def struct_class(
    name: str, bases: tuple[type, ...], fields: list[str], *, frozen: bool = False, **body: object
) -> Any:
    return type(Struct)(
        name,
        bases,
        {
            "__module__": __name__,
            "__annotations__": dict.fromkeys(fields, object),
            **body,
        },
        frozen=frozen,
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


def errors() -> list[object]:
    return [ValueError(index) for index in range(30)]


def fresh(text: str) -> str:
    return "".join([text] * 2)[len(text) :]


class CopiedInPython:
    def __deepcopy__(self, memo: object) -> "CopiedInPython":
        return CopiedInPython()

    def __hash__(self) -> int:
        raise TypeError


class Listed(list[object]):
    pass


class ListThatLooksEmpty(list[object]):
    def __len__(self) -> int:
        return 0


class DictThatLooksEmpty(dict[str, int]):
    def __init__(self, *given: dict[str, int]) -> None:
        super().__init__()
        self.given = given

    def __len__(self) -> int:
        return 0
