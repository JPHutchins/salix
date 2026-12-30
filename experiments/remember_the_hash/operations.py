import copy
import ctypes
import gc
import sys
from collections.abc import Callable, Sequence
from dataclasses import field as dataclass_field
from dataclasses import make_dataclass
from typing import Any, NamedTuple

import salix
from salix import Struct, count_by, getter, group_by, reachable, set_field

ctypes.CDLL(None).prctl(4, 0)

mark = ctypes.CDLL(None).hcreate
mark.argtypes = [ctypes.c_size_t]

Make = Callable[..., Any]
struct_type: Any = type(Struct)


class Operation(NamedTuple):
    name: str
    times: int
    prepare: Callable[[], Any]
    run: Callable[[Any], object]


def struct_of(fields: int, **options: bool) -> Any:
    return struct_type(
        f"Of{fields}",
        (Struct,),
        {"__annotations__": {f"f{index}": object for index in range(fields)}, "__module__": "m"},
        **options,
    )


def filled_by_post_init(fields: int) -> Any:
    names = tuple(f"f{index}" for index in range(fields))

    def fill(item: Any) -> None:
        set_field(item, "kept", hash(tuple([getattr(item, name) for name in names])))

    return struct_type(
        f"Of{fields}",
        (Struct,),
        {
            "__annotations__": {**dict.fromkeys(names, object), "kept": int},
            "__module__": "m",
            "kept": 0,
            "__post_init__": fill,
            "__hash__": lambda item: item.kept,
        },
    )


def named_tuple_of(fields: int) -> Any:
    return NamedTuple(f"Of{fields}", [(f"f{index}", object) for index in range(fields)])


def dataclass_of(fields: int) -> Make:
    return make_dataclass(
        f"Of{fields}",
        [(f"f{index}", object, dataclass_field()) for index in range(fields)],
        frozen=True,
        slots=True,
    )


KINDS: dict[str, Callable[[int], Make]] = {
    "struct": struct_of,
    "writable": lambda fields: struct_of(fields, frozen=False),
    "identity": lambda fields: struct_of(fields, eq=False),
    "filled": filled_by_post_init,
    "namedtuple": named_tuple_of,
    "dataclass": dataclass_of,
}


def values_of(fields: int, first: int) -> tuple[object, ...]:
    return (
        first + 100_000,
        *(f"value {index}" if index % 2 else 100_000 + index for index in range(1, fields)),
    )


def made(make: Make, fields: int, count: int) -> list[Any]:
    return [make(*values_of(fields, first)) for first in range(count)]


def hashed(items: list[Any]) -> list[Any]:
    [hash(item) for item in items]

    return items


def repeated(call: Callable[[Any], object], times: int) -> Callable[[Any], None]:
    def run(argument: Any) -> None:
        for _ in range(times):
            call(argument)

    return run


def hash_each(items: list[Any]) -> None:
    for item in items:
        hash(item)


def find_each(found: tuple[set[Any], list[Any]]) -> None:
    known, items = found
    for item in items:
        item in known  # noqa: B015


def make_each(argument: tuple[Make, tuple[object, ...], list[Any]]) -> None:
    make, values, kept = argument
    for index in range(len(kept)):
        kept[index] = make(*values)


def nothing_each(items: list[Any]) -> None:
    for _ in items:
        pass


def for_every_kind(make: Make, fields: int) -> tuple[Operation, ...]:
    return (
        Operation("construct", 500, lambda: (make, values_of(fields, 0), [None] * 500), make_each),
        Operation("free", 500, lambda: made(make, fields, 500), list.clear),
    )


def for_hashable_kinds(make: Make, fields: int) -> tuple[Operation, ...]:
    return (
        Operation("first hash", 500, lambda: made(make, fields, 500), hash_each),
        Operation("later hash", 500, lambda: hashed(made(make, fields, 500)), hash_each),
        Operation("set of new objects", 500, lambda: made(make, fields, 500), set),
        Operation("set of hashed objects", 500, lambda: hashed(made(make, fields, 500)), set),
        Operation(
            "find the same object",
            500,
            lambda: (lambda items: (set(items), items))(made(make, fields, 500)),
            find_each,
        ),
        Operation(
            "find an equal new object",
            500,
            lambda: (set(made(make, fields, 500)), made(make, fields, 500)),
            find_each,
        ),
        Operation(
            "find an equal hashed object",
            500,
            lambda: (set(made(make, fields, 500)), hashed(made(make, fields, 500))),
            find_each,
        ),
    )


def pairs(make: Make, fields: int) -> list[Any]:
    pair = struct_of(2) if make.__class__ is type(Struct) else named_tuple_of(2)

    return [
        pair(*two)
        for two in zip(made(make, fields, 500), made(make, fields, 500), strict=True)
    ]


def for_structs(make: Make, fields: int) -> tuple[Operation, ...]:
    keys = made(make, fields, 3)
    call = struct_of(2)
    calls = tuple(call(index, keys[index % 3]) for index in range(8))
    key_of = getter(call, call.f1)
    node = struct_of(fields + 1)
    parents = getter(node, node.f0)
    root = node((), *values_of(fields, 0))
    middle = tuple(node((root,), *values_of(fields, index)) for index in range(8))
    leaf = node(middle, *values_of(fields, 9))
    return (
        Operation("hash a new pair of them", 500, lambda: pairs(make, fields), hash_each),
        Operation("hash a pair again", 500, lambda: hashed(pairs(make, fields)), hash_each),
        Operation(
            "copy.copy", 500, lambda: make(*values_of(fields, 0)), repeated(copy.copy, 500)
        ),
        Operation(
            "copy.copy of a hashed one",
            500,
            lambda: hashed(made(make, fields, 1))[0],
            repeated(copy.copy, 500),
        ),
        Operation(
            "set_field",
            500,
            lambda: make(*values_of(fields, 0)),
            repeated(lambda item: set_field(item, "f0", 5), 500),
        ),
        Operation(
            "read a field",
            2000,
            lambda: make(*values_of(fields, 0)),
            repeated(lambda item: item.f0, 2000),
        ),
        Operation(
            "count_by 8, keyed by them", 300, lambda: calls, repeated(lambda it: count_by(key_of, it), 300)
        ),
        Operation(
            "group_by 8, keyed by them", 300, lambda: calls, repeated(lambda it: group_by(key_of, it), 300)
        ),
        Operation(
            "reachable, 10 of them",
            300,
            lambda: (leaf,),
            repeated(lambda it: reachable(parents, it), 300),
        ),
    )


def operations(kind: str, fields: int) -> tuple[Operation, ...]:
    make = KINDS[kind](fields)

    return (
        Operation("empty loop", 500, lambda: [None] * 500, nothing_each),
        Operation("empty call", 500, lambda: None, repeated(lambda _: None, 500)),
        *for_every_kind(make, fields),
        *(for_hashable_kinds(make, fields) if kind != "writable" else ()),
        *(for_structs(make, fields) if kind == "struct" else ()),
        Operation("make the class", 20, lambda: fields, repeated(KINDS[kind], 20)),
    )


def main(build: str, kind: str, fields: int, layout: int, arguments: Sequence[str]) -> None:
    assert salix.__file__ is not None and salix.__file__.startswith(build)
    gc.disable()
    made_before = [type("Before", (), {}) for _ in range(layout * 3)]
    kept = [bytearray(24 * index % 512 + 16) for index in range(layout * 37)]
    chosen = operations(kind, fields)

    if arguments == ["names"]:
        print("\n".join(f"{operation.times}\t{operation.name}" for operation in chosen))
        return

    for operation in chosen:
        operation.run(operation.prepare())
        operation.run(operation.prepare())

    for operation in chosen:
        argument = operation.prepare()
        mark(0)
        operation.run(argument)
        mark(0)
        del argument

    assert len(made_before) == layout * 3 and len(kept) == layout * 37


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5:])
