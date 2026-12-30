import functools
import random
import re
from collections.abc import Callable, Iterable, Mapping
from typing import Final, NamedTuple, TypeVar

from hostile import RACING_THREADS, Outcome, Statement, Strike
from productions import (
    EXCEPTION_FIELDS,
    EXCEPTIONS,
    FIELDS,
    HOOKS,
    METACLASS_HOOKS,
    PRODUCTIONS,
    PROPERTIES,
    SHALLOW,
    Hook,
)

DEEPEST: Final = 4
PLAIN_KEYS: Final = ("'{}'", "'{}'", "fresh('{}')")
STRIKES_PER_PROGRAM: Final = 8

Item = TypeVar("Item")


class FieldPlan(NamedTuple):
    name: str
    required: bool
    keyword_only: bool


class StructPlan(NamedTuple):
    name: str
    fields: tuple[FieldPlan, ...]
    frozen: bool
    parent: str
    own_fields: tuple[FieldPlan, ...]


PLAIN_STRUCT: Final = StructPlan("Struct", (), True, "object", ())


class World(NamedTuple):
    structs: tuple[StructPlan, ...] = ()
    mixins: tuple[str, ...] = ()
    hostiles: tuple[str, ...] = ()
    metaclasses: tuple[str, ...] = ()
    instances: tuple[str, ...] = ()
    containers: tuple[str, ...] = ()
    results: tuple[str, ...] = ()


class Program(NamedTuple):
    world: World
    statements: tuple[Statement, ...]


def program_of(seed: int) -> Program:
    dice = random.Random(seed)
    return functools.reduce(
        lambda program, step: extended(program, *step(dice, program.world)),
        (
            *(add_hostile,) * dice.choice((1, 1, 2)),
            *(add_mixin,) * dice.choice((0, 1, 1, 2, 3)),
            *(add_metaclass,) * dice.choice((0, 0, 0, 0, 1)),
            *(add_struct,) * dice.choice((1, 1, 2, 3)),
            *(add_twin,) * dice.choice((0, 0, 1)),
            *(add_container,) * dice.choice((0, 1, 2)),
            *(add_instance,) * dice.choice((1, 2, 3)),
            *(add_container,) * dice.choice((0, 1)),
            *(add_step,) * dice.choice((2, 3, 4, 5, 6)),
        ),
        Program(World(), ()),
    )


def strikes_of(seed: int, program: Program, outcomes: tuple[Outcome, ...]) -> tuple[Strike, ...]:
    dice = random.Random(f"strikes {seed}")
    reachable = tuple(index for index, outcome in enumerate(outcomes) if outcome.calls)
    return tuple(
        Strike(index, dice.randint(1, outcomes[index].calls), actions_of(dice, program.world))
        for index in (dice.choice(reachable) for _ in range(STRIKES_PER_PROGRAM) if reachable)
    )


def lanes_of(seed: int, program: Program) -> tuple[tuple[str, ...], ...]:
    dice = random.Random(f"lanes {seed}")
    return tuple(
        tuple(
            expand(dice, program.world, token)
            for token in dice.choices(("STEP", "ACTION"), (3, 1), k=6)
        )
        for _ in range(RACING_THREADS)
    )


def actions_of(dice: random.Random, world: World) -> tuple[str, ...]:
    struck = world._replace(instances=world.instances + ("subject[0]", "subject[-1]") * 2)
    return (
        *(expand(dice, struck, "ACTION") for _ in range(dice.choice((1, 1, 2, 3)))),
        *dice.choice((("release_everything()",), ("release_everything()",), ("gc.collect()",), ())),
    )


def extended(program: Program, world: World, statement: Statement) -> Program:
    return Program(world, (*program.statements, statement, *fallback(world, statement.target)))


def fallback(world: World, target: str) -> tuple[Statement, ...]:
    return tuple(
        Statement(target, f"if '{target}' not in globals(): {target} = {substitute}")
        for substitute in (
            *(
                f"Meta('{struct.name}', (Struct,), {plain_namespace(struct.fields)}, frozen={struct.frozen})"
                for struct in world.structs
                if struct.name == target
            ),
            *(
                f"type('{target}', (Root,), {{'__slots__': ()}})"
                for _ in range(target in world.mixins)
            ),
            *(f"type('{target}', (), {{}})" for _ in range(target in world.hostiles)),
            *(f"bare({world.structs[-1].name})" for _ in range(target in world.instances)),
        )
    )


def plain_namespace(fields: tuple[FieldPlan, ...]) -> str:
    return dictionary(
        "'__module__': 'program'",
        "'__annotations__': " + dictionary(*(f"'{field.name}': int" for field in fields)),
        *(
            f"'{field.name}': field({'' if field.required else 'default=3, '}kw_only={field.keyword_only})"
            for field in fields
            if field.keyword_only or not field.required
        ),
    )


def add_hostile(dice: random.Random, world: World) -> tuple[World, Statement]:
    name = f"H{len(world.hostiles)}"
    return world._replace(hostiles=(*world.hostiles, name)), class_statement(
        name,
        dice.choice(
            (
                "",
                "",
                "",
                "",
                "str",
                "int",
                "float",
                "tuple",
                "list",
                "dict",
                "set",
                "bytearray",
                "Exception",
                "Root",
            )
        ),
        (
            *hook_lines(dice, world, HOOKS, dice.choice((2, 4, 6, 9))),
            *property_lines(dice, world, 0.15),
        ),
    )


def add_mixin(dice: random.Random, world: World) -> tuple[World, Statement]:
    name = f"M{len(world.mixins)}"
    base = dice.choice(("Root", *world.mixins))
    return world._replace(mixins=(*world.mixins, name)), (
        class_statement(
            name,
            base,
            (
                "__slots__ = ()",
                *hook_lines(dice, world, HOOKS, dice.choice((0, 1, 2, 3))),
                *property_lines(dice, world, 0.1),
            ),
        )
        if dice.random() < 0.5
        else Statement(
            name,
            f"{name} = type('{name}', ({base},), "
            + dictionary(
                "'__slots__': ()",
                "'__module__': 'program'",
                *(
                    f"{expand(dice, world, 'HOSTILEKEY')}: {expand(dice, world, 'VALUE')}"
                    for _ in range(dice.choice((0, 1, 2, 3)))
                ),
                *hook_items(dice, world, HOOKS, dice.choice((0, 1, 2, 3))),
            )
            + ")",
        )
    )


def add_metaclass(dice: random.Random, world: World) -> tuple[World, Statement]:
    name = f"T{len(world.metaclasses)}"
    return world._replace(metaclasses=(*world.metaclasses, name)), class_statement(
        name, "Meta", hook_lines(dice, world, METACLASS_HOOKS, dice.choice((1, 1, 2, 3)))
    )


def add_struct(dice: random.Random, world: World) -> tuple[World, Statement]:
    name = f"S{len(world.structs)}"
    parent = dice.choice((*world.structs, PLAIN_STRUCT, PLAIN_STRUCT))
    inherited = {field.name for field in parent.fields}
    all_keyword_only = dice.random() < 0.1
    exceptions = chosen(dice, 0.15, EXCEPTIONS)
    fields = field_plans(
        dice,
        tuple(name for name in field_names(dice, exceptions) if name not in inherited),
        any(not field.required and not field.keyword_only for field in parent.fields),
        all_keyword_only,
    )
    parent_first = dice.random() < 0.35
    bases = (
        *((parent.name,) if parent_first else ()),
        *sorted(
            dice.sample(world.mixins, min(len(world.mixins), dice.choice((0, 1, 1, 1, 2)))),
            reverse=True,
        ),
        *exceptions,
        *chosen(dice, 0.05, ("dict", "list", "int", "tuple", "str")),
        *chosen(dice, 0.08, world.hostiles),
        *(f"{hostile}()" for hostile in chosen(dice, 0.03, world.hostiles)),
        *(() if parent_first else (parent.name,)),
        *chosen(dice, 0.06, ("Generic[Variable]",)),
    )
    options = effective_options(
        *chosen(dice, 0.8, tuple(f"metaclass={metaclass}" for metaclass in world.metaclasses)),
        *(expand(dice, world, "OPTION") for _ in range(dice.choice((0, 0, 1, 1, 2)))),
        *(("kw_only=True",) if all_keyword_only else ()),
        *((f"frozen={parent.frozen}",) if parent is not PLAIN_STRUCT else ()),
    )
    return world._replace(
        structs=(
            *world.structs,
            StructPlan(
                name, parent.fields + fields, "frozen=False" not in options, parent.name, fields
            ),
        )
    ), (
        class_statement(
            name,
            ", ".join((*bases, *options)),
            (
                *(
                    f"{field.name}: {annotation(dice, world)}{default_suffix(dice, world, field)}"
                    for field in fields
                ),
                *hook_lines(dice, world, HOOKS, dice.choice((0, 0, 1, 2, 3))),
                *property_lines(dice, world, 0.08),
            ),
        )
        if dice.random() < 0.6
        else Statement(
            name,
            f"{name} = {metaclass_called(options)}({', '.join((repr(name), tuple_of(base for base in bases if not base.endswith(('()', ']'))), struct_namespace(dice, world, fields), *(option for option in options if not option.startswith('metaclass='))))})",
        )
    )


def add_twin(dice: random.Random, world: World) -> tuple[World, Statement]:
    name = f"S{len(world.structs)}"
    original = dice.choice(world.structs)
    return world._replace(structs=(*world.structs, original._replace(name=name))), Statement(
        name,
        f"{name} = Meta('{name}', ({original.parent},), {plain_namespace(original.own_fields)}, frozen={original.frozen})",
    )


def add_container(dice: random.Random, world: World) -> tuple[World, Statement]:
    name = f"c{len(world.containers)}"
    return world._replace(containers=(*world.containers, name)), Statement(
        name,
        f"{name} = "
        + expand_template(
            dice,
            world,
            dice.choice(
                (
                    "[VALUE, VALUE, VALUE]",
                    "[CONSTRUCTION, CONSTRUCTION]",
                    "{KEYTEXT: VALUE, KEYTEXT: VALUE}",
                    "Space({KEY: VALUE})",
                )
            ),
            1,
        ),
    )


def add_instance(dice: random.Random, world: World) -> tuple[World, Statement]:
    name = f"i{len(world.instances)}"
    return world._replace(instances=(*world.instances, name)), Statement(
        name, f"{name} = {construction(dice, world, 1)}"
    )


def add_step(dice: random.Random, world: World) -> tuple[World, Statement]:
    name = f"r{len(world.results)}"
    return world._replace(results=(*world.results, name)), Statement(
        name, f"{name} = {expand(dice, world, 'STEP')}"
    )


def class_statement(name: str, header: str, body: Iterable[str]) -> Statement:
    return Statement(
        name, "\n    ".join((f"class {name}({header}):", "__module__ = 'program'", *body))
    )


def hook_lines(
    dice: random.Random, world: World, hooks: Mapping[str, Hook], count: int
) -> tuple[str, ...]:
    return tuple(
        f"def {name}({hooks[name].parameters}): return {hook_result(dice, world, hooks[name])}"
        for name in sampled_hooks(dice, hooks, count)
    )


def hook_items(
    dice: random.Random, world: World, hooks: Mapping[str, Hook], count: int
) -> tuple[str, ...]:
    return tuple(
        f"'{name}': lambda {hooks[name].parameters}: {hook_result(dice, world, without_super(hooks[name]))}"
        for name in sampled_hooks(dice, hooks, count)
    )


def sampled_hooks(dice: random.Random, hooks: Mapping[str, Hook], count: int) -> tuple[str, ...]:
    names = dice.sample(sorted(hooks), count)
    return (*names, *(("__init__",) if "__new__" in names and "__init__" not in names else ()))


def without_super(hook: Hook) -> Hook:
    return hook._replace(
        results=tuple(result for result in hook.results if "super()" not in result) or ("None",)
    )


def hook_result(dice: random.Random, world: World, hook: Hook) -> str:
    return (
        f"{'finalize' if hook.parameters == 'dying' else 'tick'}({', '.join(parameter.split('=')[0] for parameter in hook.parameters.split(', ') if not parameter.startswith('**'))})"
        f" or {expand_template(dice, world, dice.choice(hook.results), 2)}"
    )


def property_lines(dice: random.Random, world: World, probability: float) -> tuple[str, ...]:
    return tuple(
        f"{name} = property(lambda self: tick(self) or {expand(dice, world, 'VALUE', 2)})"
        for name in chosen(dice, probability, PROPERTIES)
    )


def field_names(dice: random.Random, exceptions: tuple[str, ...]) -> tuple[str, ...]:
    names = dice.sample(
        FIELDS + EXCEPTION_FIELDS if exceptions and dice.random() < 0.6 else FIELDS,
        dice.choice((0, 1, 2, 2, 3)),
    )
    return (
        *names,
        *(
            ("exceptions",)
            if any("Group" in name for name in exceptions) and "exceptions" not in names
            else ()
        ),
    )


def field_plans(
    dice: random.Random, names: tuple[str, ...], after_default: bool, all_keyword_only: bool
) -> tuple[FieldPlan, ...]:
    if not names:
        return ()
    keyword_only = all_keyword_only or dice.random() < 0.1
    required = dice.random() < 0.6 and (keyword_only or not after_default)
    return (
        FieldPlan(names[0], required, keyword_only),
        *field_plans(
            dice, names[1:], after_default or not (required or keyword_only), all_keyword_only
        ),
    )


def annotation(dice: random.Random, world: World) -> str:
    return expand(dice, world, "ANNOTATION", 2) if dice.random() < 0.4 else "int"


def default_suffix(dice: random.Random, world: World, field: FieldPlan) -> str:
    return (
        f" = {default_of(dice, world, field)}" if field.keyword_only or not field.required else ""
    )


def default_of(dice: random.Random, world: World, field: FieldPlan) -> str:
    value = expand(dice, world, "VALUE", 1)
    return (
        f"field({'' if field.required else f'default={value}, '}kw_only=True)"
        if field.keyword_only
        else dice.choice((value, value, value, f"field(default={value})"))
    )


def struct_namespace(dice: random.Random, world: World, fields: tuple[FieldPlan, ...]) -> str:
    return dictionary(
        "'__module__': 'program'",
        *(
            f"{expand(dice, world, 'HOSTILEKEY')}: {expand(dice, world, 'VALUE', 1)}"
            for _ in range(dice.choice((0, 0, 1, 2)))
        ),
        "'__annotations__': "
        + dictionary(
            *(
                f"{dice.choice(PLAIN_KEYS).format(field.name)}: {annotation(dice, world)}"
                for field in fields
            )
        ),
        *(
            f"{field_key(dice, field)}: {default_of(dice, world, field)}"
            for field in fields
            if field.keyword_only or not field.required
        ),
        *hook_items(dice, world, HOOKS, dice.choice((0, 0, 1, 2))),
    )


def field_key(dice: random.Random, field: FieldPlan) -> str:
    return dice.choice((*PLAIN_KEYS, "Text('{}')")).format(field.name)


def construction(dice: random.Random, world: World, depth: int) -> str:
    return (
        constructed(dice, world, dice.choice(world.structs), depth)
        if world.structs
        else "HOSTILE()"
    )


def constructed(dice: random.Random, world: World, struct: StructPlan, depth: int) -> str:
    return f"{struct.name}({', '.join((*positional_arguments(dice, world, struct, depth), *keyword_arguments(dice, world, struct, depth)))})"


def positional_arguments(
    dice: random.Random, world: World, struct: StructPlan, depth: int
) -> tuple[str, ...]:
    positional = tuple(field for field in struct.fields if not field.keyword_only)
    return (
        *(
            value_for(dice, world, field, depth)
            for field in positional[
                : dice.randint(sum(field.required for field in positional), len(positional))
            ]
        ),
        *(expand(dice, world, "VALUE", depth + 1) for _ in range(dice.random() < 0.03)),
    )


def value_for(dice: random.Random, world: World, field: FieldPlan, depth: int) -> str:
    return expand(
        dice,
        world,
        "RAISABLES" if field.name == "exceptions" and dice.random() < 0.8 else "VALUE",
        depth + 1,
    )


def keyword_arguments(
    dice: random.Random, world: World, struct: StructPlan, depth: int
) -> tuple[str, ...]:
    return tuple(
        f"{field.name}={value_for(dice, world, field, depth)}"
        for field in struct.fields
        if field.keyword_only and (field.required or dice.random() < 0.5)
    )


def twins(dice: random.Random, world: World, depth: int) -> str:
    struct = dice.choice(world.structs)
    return f"[{constructed(dice, world, struct, depth)}, {constructed(dice, world, struct, depth)}]"


def complete_mapping(dice: random.Random, world: World, struct: StructPlan, depth: int) -> str:
    return dictionary(
        *(
            f"{field_key(dice, field)}: {value_for(dice, world, field, depth)}"
            for field in struct.fields
            if field.required or dice.random() < 0.7
        )
    )


def from_mapping(dice: random.Random, world: World, depth: int) -> str:
    struct = dice.choice(world.structs)
    return f"from_mapping({struct.name}, {dice.choice(('{}', 'Table({})', 'Ledger({})', 'Ledger({})', 'Space({})')).format(complete_mapping(dice, world, struct, depth))})"


def keyworded(dice: random.Random, world: World, depth: int) -> str:
    struct = dice.choice(world.structs)
    return f"{struct.name}(**{complete_mapping(dice, world, struct, depth)})"


def getter(dice: random.Random, world: World, depth: int) -> str:
    struct = dice.choice(world.structs)
    field = dice.choice(struct.fields).name if struct.fields else dice.choice(FIELDS)
    return f"getter({struct.name}, {struct.name}.{field})"


def dictionary(*items: str) -> str:
    return f"{{{', '.join(items)}}}"


def tuple_of(items: Iterable[str]) -> str:
    return f"({''.join(f'{item}, ' for item in items)})"


def chosen(dice: random.Random, probability: float, items: tuple[Item, ...]) -> tuple[Item, ...]:
    return (dice.choice(items),) if items and dice.random() < probability else ()


def effective_options(*options: str) -> tuple[str, ...]:
    return tuple(
        f"{name}={value}" for name, value in dict(option.split("=") for option in options).items()
    )


def metaclass_called(options: tuple[str, ...]) -> str:
    return dict(option.split("=") for option in options).get("metaclass", "Meta")


def expand(dice: random.Random, world: World, token: str, depth: int = 0) -> str:
    return expand_template(
        dice,
        world,
        dice.choice((SHALLOW if depth >= DEEPEST and token in SHALLOW else PRODUCTIONS)[token]),
        depth + 1,
    )


def expand_template(dice: random.Random, world: World, template: str, depth: int) -> str:
    return re.sub(
        r"\b[A-Z]{3,}\b", lambda token: replacement(dice, world, token.group(), depth), template
    )


def replacement(dice: random.Random, world: World, token: str, depth: int) -> str:
    if token in PRODUCTIONS:
        return expand(dice, world, token, depth)
    if token in STRUCTURES:
        return STRUCTURES[token](dice, world, depth) if world.structs else "None"
    if token in NAMES:
        return dice.choice(NAMES[token](world) or ("None",))
    return token


def instance(dice: random.Random, world: World, depth: int) -> str:
    return (
        dice.choice(world.instances)
        if world.instances and (depth >= DEEPEST or dice.random() < 0.6)
        else construction(dice, world, depth)
        if depth <= DEEPEST
        else "None"
    )


STRUCTURES: Final[Mapping[str, Callable[[random.Random, World, int], str]]] = {
    "CONSTRUCTION": lambda dice, world, depth: (
        construction(dice, world, depth) if depth <= DEEPEST else "None"
    ),
    "INSTANCE": instance,
    "TWINS": twins,
    "FROMMAPPING": from_mapping,
    "KEYWORDED": keyworded,
    "GETTER": getter,
}

NAMES: Final[Mapping[str, Callable[[World], tuple[str, ...]]]] = {
    "FIELD": lambda world: (
        *FIELDS,
        *tuple(field.name for struct in world.structs for field in struct.fields) * 3,
    ),
    "STRUCT": lambda world: tuple(struct.name for struct in world.structs),
    "MIXIN": lambda world: world.mixins or ("Root",),
    "HOSTILE": lambda world: world.hostiles or ("Root",),
    "CLASS": lambda world: (
        world.hostiles + world.mixins + tuple(struct.name for struct in world.structs)
    ),
    "KNOWN": lambda world: world.containers * 3 + world.instances + world.results,
}
