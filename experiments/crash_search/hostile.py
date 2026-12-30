import builtins
import collections
import contextlib
import copy
import copyreg
import dataclasses
import functools
import gc
import inspect
import itertools
import pickle
import re
import sys
import threading
import traceback
import types
import typing
import weakref
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Any, Final, NamedTuple

import salix

CALLS_PER_RUN: Final = 3000
CALLS_PER_RACE: Final = 5000
RACING_THREADS: Final = 4
ROUNDS_PER_RACE: Final = 15


class Statement(NamedTuple):
    target: str
    source: str


class Strike(NamedTuple):
    statement: int
    call: int
    actions: tuple[str, ...]


class Outcome(NamedTuple):
    answer: str
    calls: int


class Report(NamedTuple):
    outcomes: tuple[Outcome, ...]
    internal_errors: tuple[str, ...]


def execute(statements: tuple[Statement, ...], strike: Strike | None) -> Report:
    with program_names(CALLS_PER_RUN) as names:
        outcomes = tuple(
            run_statement(
                statement, names, strike if strike and strike.statement == index else None
            )
            for index, statement in enumerate(statements)
        )
        return Report((*outcomes, finish(names)), tuple(CLOCK.internal_errors))


def race(statements: tuple[Statement, ...], lanes: tuple[tuple[str, ...], ...]) -> Report:
    with program_names(CALLS_PER_RACE) as names:
        for statement in statements:
            run_statement(statement, names, None)
        start = threading.Barrier(len(lanes))
        threads = tuple(
            threading.Thread(target=run_lane, args=(start, lane, names)) for lane in lanes
        )
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        finish(names)
        return Report((), tuple(CLOCK.internal_errors))


def run_lane(start: threading.Barrier, lane: tuple[str, ...], names: dict[str, Any]) -> None:
    start.wait()
    for source in lane * ROUNDS_PER_RACE:
        answer_of(functools.partial(run_source, source, names, {"subject": (None,)}))


@contextlib.contextmanager
def program_names(call_limit: int) -> Iterator[dict[str, Any]]:
    module = types.ModuleType("program")
    vars(module).update(VOCABULARY)
    tables = tuple((table, dict(table)) for table in SHARED_TABLES)
    threshold = gc.get_threshold()
    sys.modules["program"] = module
    CLOCK.begin_run(vars(module), call_limit)
    try:
        yield vars(module)
    finally:
        CLOCK.begin_run({}, call_limit)
        gc.set_threshold(*threshold)
        for table, original in tables:
            table.clear()
            table.update(original)


def finish(names: dict[str, Any]) -> Outcome:
    CLOCK.begin_statement(None)
    for forget in vars(typing)["_cleanups"]:
        forget()
    return Outcome(answer_of(names.clear) + answer_of(lambda: gc.collect() * 0), CLOCK.calls)


def run_statement(statement: Statement, names: dict[str, Any], strike: Strike | None) -> Outcome:
    CLOCK.begin_statement(strike)
    return Outcome(
        answer_of(lambda: run_source(statement.source, names))
        + answer_of(lambda: names.get(statement.target)),
        CLOCK.calls,
    )


@functools.lru_cache(maxsize=4096)
def compiled(source: str) -> types.CodeType:
    return compile(source, "<program>", "exec", dont_inherit=True)


class Interrupted(Exception):
    pass


class Exhausted(BaseException):
    pass


class Clock:
    def __init__(self) -> None:
        self.calls = 0
        self.calls_in_run = 0
        self.call_limit = CALLS_PER_RUN
        self.strike: Strike | None = None
        self.names: dict[str, Any] = {}
        self.internal_errors: list[str] = []
        self.reused_memory: list[object] = []
        self.ledgers: list[list[Any]] = []
        self.dying: list[int] = []

    def begin_run(self, names: dict[str, Any], call_limit: int) -> None:
        self.calls_in_run = 0
        self.call_limit = call_limit
        self.names = names
        self.internal_errors = []
        self.reused_memory = []
        self.ledgers = []
        self.dying = []
        self.begin_statement(None)

    def begin_statement(self, strike: Strike | None) -> None:
        self.calls = 0
        self.strike = strike

    def advance(self, subject: tuple[Any, ...]) -> None:
        self.calls += 1
        self.calls_in_run += 1
        if self.calls_in_run > self.call_limit:
            raise Exhausted
        if self.strike is not None and self.calls == self.strike.call:
            self.act(self.strike.actions, subject)

    def act(self, actions: tuple[str, ...], subject: tuple[Any, ...]) -> None:
        for action in actions:
            if action == "interrupt":
                raise Interrupted
            answer_of(functools.partial(run_source, action, self.names, {"subject": subject}))
            self.reused_memory.append(reuse_freed_memory())


CLOCK: Final = Clock()


def reuse_freed_memory() -> object:
    return [
        (tuple(["reused"] * size), ["reused"] * size, {"reused": size}, float(size), Reused())
        for _ in range(3)
        for size in range(1, 21)
    ] + [bytes([127]) * size for size in (*range(1, 512, 16), *range(512, 4096, 64))]


class Reused:
    pass


def tick(*subject: Any) -> Any:
    CLOCK.advance(subject)
    return None


def finalize(dying: Any) -> Any:
    CLOCK.dying.append(id(dying))
    try:
        return tick()
    finally:
        CLOCK.dying.pop()


def run_source(
    source: str, names: dict[str, Any], local_names: dict[str, Any] | None = None
) -> None:
    exec(compiled(source), names, local_names)


def answer_of(function: Callable[[], object]) -> str:
    try:
        return describe(function())
    except BaseException as error:  # noqa: BLE001
        record_internal_errors(error)
        return describe_error(error)


def record_internal_errors(error: BaseException | None) -> None:
    CLOCK.internal_errors.extend(
        describe_error(linked) for linked in linked_errors(error) if type(linked) is SystemError
    )


def linked_errors(error: BaseException | None) -> Iterator[BaseException]:
    pending = [error]
    seen: list[BaseException] = []
    while pending:
        current = pending.pop()
        if current is not None and not any(current is known for known in seen):
            seen.append(current)
            pending.extend((read_cause(current), read_context(current)))
            yield current


read_cause: Final[Any] = vars(BaseException)["__cause__"].__get__
read_context: Final[Any] = vars(BaseException)["__context__"].__get__
read_arguments: Final[Any] = vars(BaseException)["args"].__get__
read_type_name: Final[Any] = vars(type)["__name__"].__get__


def describe_error(error: BaseException) -> str:
    return ":".join(
        (
            read_type_name(type(error)),
            *(without_addresses(text) for text in read_arguments(error)[:1] if type(text) is str),
        )
    )


def describe(value: object, depth: int = 0) -> str:
    match value:
        case str() if type(value) is str:
            return without_addresses(value)
        case None | bool():
            return str(value)
        case int() if type(value) is int:
            return without_addresses(str(value))
        case tuple() | list() if type(value) in (tuple, list) and depth < 3:
            return f"[{','.join(describe(item, depth + 1) for item in value[:12])}]"
        case dict() if type(value) is dict and depth < 3:
            return (
                f"{{{','.join(describe(item, depth + 1) for item in list(value.values())[:12])}}}"
            )
        case _:
            return f"<{read_type_name(type(value))}>"


def without_addresses(text: str) -> str:
    return re.sub(r"0x[0-9a-fA-F]+|-?\d{6,}", "#", text[:400])


def record_unraisable(unraisable: Any) -> None:
    record_internal_errors(unraisable.exc_value)


def fresh(text: str) -> str:
    return "".join([*text])


def release(*names: str) -> None:
    for name in names:
        CLOCK.names.pop(name, None)
    gc.collect()


def release_everything() -> None:
    release(*(name for name in CLOCK.names if name not in VOCABULARY and not name.startswith("__")))


def bare(owner: Any) -> Any:
    return owner(
        **{
            name: [ValueError("text")] if name == "exceptions" else fresh("text")
            for name in owner.__struct_fields__
        }
    )


def struct_slots(instance: Any) -> tuple[Any, ...]:
    return tuple(
        member
        for owner in type(instance).__mro__
        for member in vars(owner).values()
        if type(member) is types.MemberDescriptorType
    )


def strip(instance: Any) -> None:
    for member in struct_slots(instance):
        with contextlib.suppress(AttributeError, TypeError):
            member.__delete__(instance)


def refill(instance: Any, value: Callable[[], object]) -> None:
    for member in struct_slots(instance):
        with contextlib.suppress(AttributeError, TypeError):
            member.__set__(instance, value())


def reclass(instance: Any) -> None:
    for candidate in [*CLOCK.names.values()]:
        if (
            isinstance(candidate, type(salix.Struct))
            and candidate is not type(instance)
            and id(instance) not in CLOCK.dying
        ):
            with contextlib.suppress(AttributeError, TypeError):
                object.__setattr__(instance, "__class__", candidate)


def every_struct_instance() -> tuple[Any, ...]:
    return tuple(
        candidate for candidate in gc.get_objects() if issubclass(type(candidate), salix.Struct)
    )


def strip_every_instance() -> None:
    for instance in every_struct_instance():
        strip(instance)


def refill_every_instance(value: Callable[[], object]) -> None:
    for instance in every_struct_instance():
        refill(instance, value)


def abandon(owner: Any) -> None:
    successors = tuple(successors_of(owner))
    for instance in every_struct_instance():
        if type(instance) is owner and id(instance) not in CLOCK.dying:
            for successor in successors:
                with contextlib.suppress(AttributeError, TypeError):
                    object.__setattr__(instance, "__class__", successor)
    release(*(name for name, value in [*CLOCK.names.items()] if value is owner))


def successors_of(owner: Any) -> Iterator[Any]:
    for frozen in (True, False):
        with contextlib.suppress(Exception):
            yield VOCABULARY["Meta"](
                owner.__name__,
                owner.__bases__,
                {
                    "__annotations__": {name: int for name in own_slots(owner)},
                    **{name: salix.field(default=3) for name in own_slots(owner)},
                },
                frozen=frozen,
            )


def own_slots(owner: Any) -> tuple[str, ...]:
    return tuple(
        name
        for name, member in vars(owner).items()
        if type(name) is str and type(member) is types.MemberDescriptorType
    )


def rewrite_ledgers(entry: Callable[[], object]) -> None:
    for ledger in tuple(CLOCK.ledgers):
        ledger[:] = [entry() for _ in ledger]


def clear_ledgers() -> None:
    for ledger in tuple(CLOCK.ledgers):
        ledger.clear()


def rebase(owner: Any, *added: Any) -> None:
    for ancestor in owner.__mro__:
        with contextlib.suppress(AttributeError, TypeError):
            ancestor.__bases__ = (
                *(base for base in added if base not in ancestor.__mro__),
                *ancestor.__bases__,
            )


def throw(error: Any) -> str:
    try:
        raise error
    except BaseException as caught:  # noqa: BLE001
        return "".join(traceback.format_exception(type(caught), caught, caught.__traceback__))


def match_positionally(value: object, owner: Any) -> object:
    match value:
        case owner(first, second):
            return (first, second)
        case owner(first):
            return first
        case owner():
            return ()
        case _:
            return None


class Root:
    __slots__ = ()


class Key:
    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name

    def __hash__(self) -> int:
        return hash(self.name)

    def __eq__(self, other: object) -> bool:
        return bool(tick(self, other))


class EqualKey(Key):
    __slots__ = ()
    __hash__ = Key.__hash__

    def __eq__(self, other: object) -> bool:
        return tick(self, other) or other == self.name


class Text(str):
    __slots__ = ()

    def __hash__(self) -> int:
        return tick(self) or str.__hash__(self)

    def __eq__(self, other: object) -> bool:
        return tick(self, other) or str.__eq__(self, other)


class Stream:
    def __init__(self, items: Iterable[Any]) -> None:
        self.items = [*items]

    def __iter__(self) -> Iterator[Any]:
        return tick(self) or self

    def __length_hint__(self) -> int:
        return tick(self) or len(self.items)

    def __next__(self) -> Any:
        tick(self)
        if not self.items:
            raise StopIteration
        return self.items.pop(0)


class Sequence:
    def __init__(self, items: Iterable[Any]) -> None:
        self.items = [*items]

    def __len__(self) -> int:
        return tick(self) or len(self.items)

    def __getitem__(self, index: int) -> Any:
        return tick(self) or self.items[index]


class Table(Mapping[Any, Any]):
    def __init__(self, items: Mapping[Any, Any]) -> None:
        self.items_by_key = {**items} if all(type(key) is str for key in items) else dict(items)

    def keys(self) -> Any:
        return tick(self) or Stream(self.items_by_key)

    def __len__(self) -> int:
        return tick(self) or len(self.items_by_key)

    def __contains__(self, key: object) -> bool:
        return tick(self) or key in self.items_by_key

    def __iter__(self) -> Iterator[Any]:
        return tick(self) or Stream(self.items_by_key)

    def __getitem__(self, key: Any) -> Any:
        return tick(self) or self.items_by_key.pop(key)


class Ledger(Table):
    def __init__(self, items: Mapping[Any, Any]) -> None:
        super().__init__(items)
        self.pairs = [*self.items_by_key.items()]
        CLOCK.ledgers.append(self.pairs)

    def items(self) -> Any:
        return tick(self) or self.pairs


class Space(dict[Any, Any]):
    def __getitem__(self, key: Any) -> Any:
        return tick(self) or dict.__getitem__(self, key)

    def __setitem__(self, key: Any, value: Any) -> Any:
        return tick(self) or dict.__setitem__(self, key, value)

    def get(self, key: Any, default: Any = None) -> Any:
        return tick(self) or dict.get(self, key, default)

    def keys(self) -> Any:
        return tick(self) or dict.keys(self)

    def items(self) -> Any:
        return tick(self) or dict.items(self)

    def __iter__(self) -> Iterator[Any]:
        return tick(self) or dict.__iter__(self)

    def __contains__(self, key: object) -> bool:
        return tick(self) or dict.__contains__(self, key)


SHARED_TABLES: Final[tuple[dict[Any, Any], ...]] = (
    sys.modules,
    copyreg.dispatch_table,
    vars(copy)["_deepcopy_dispatch"],
    vars(copy),
    vars(copyreg),
    vars(salix),
)

VOCABULARY: Final[Mapping[str, Any]] = types.MappingProxyType(
    {
        **{name: getattr(salix, name) for name in dir(salix) if not name.startswith("_")},
        **{
            function.__name__: function
            for function in (
                tick,
                finalize,
                bare,
                fresh,
                release,
                release_everything,
                strip,
                refill,
                reclass,
                rebase,
                strip_every_instance,
                refill_every_instance,
                abandon,
                rewrite_ledgers,
                clear_ledgers,
                throw,
                match_positionally,
                Root,
                Key,
                EqualKey,
                Text,
                Stream,
                Sequence,
                Table,
                Ledger,
                Space,
            )
        },
        **{
            module.__name__: module
            for module in (
                collections,
                copy,
                copyreg,
                functools,
                gc,
                inspect,
                itertools,
                pickle,
                salix,
                sys,
                types,
                weakref,
            )
        },
        **{
            name: getattr(typing, name)
            for name in ("Annotated", "Any", "ClassVar", "Generic", "Optional")
        },
        "InitVar": dataclasses.InitVar,
        "KW_ONLY": dataclasses.KW_ONLY,
        "Variable": typing.TypeVar("Variable"),
        "Meta": type(salix.Struct),
        "__builtins__": builtins,
    }
)
