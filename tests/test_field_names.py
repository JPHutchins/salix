import itertools
import json
import sys
from collections.abc import Callable, Iterator, Mapping
from dataclasses import InitVar
from types import new_class
from typing import Any

import pytest

from salix import Struct, fields, from_mapping, replace, set_field, to_dict


def assembled(name: str) -> str:
    return "".join([*name])


def made(annotations: dict[str, object], base: type[Struct] = Struct) -> type[Any]:
    return new_class("Made", (base,), exec_body=lambda namespace: namespace.update(__annotations__=annotations))


def made_from(names: tuple[str, ...]) -> type[Any]:
    return made({assembled(name): int for name in names})


FIRST_AND_SECOND = ("first", "second")


def test_a_class_made_at_runtime_holds_the_interned_names() -> None:
    cls = made_from(FIRST_AND_SECOND)

    assert assembled("first") is not sys.intern("first")
    for names in (cls._struct_fields_, tuple(to_dict(cls(1, 2))), tuple(field.name for field in fields(cls))):
        assert names == FIRST_AND_SECOND
        assert all(name is sys.intern(expected) for name, expected in zip(names, FIRST_AND_SECOND, strict=True))


def test_a_subclass_made_at_runtime_holds_the_interned_names_of_both() -> None:
    cls = made({assembled("third"): int, assembled("seed"): InitVar[int]}, base=made_from(FIRST_AND_SECOND))

    assert cls._struct_fields_ == (*FIRST_AND_SECOND, "third")
    assert all(name is sys.intern(assembled(name)) for name in cls._struct_fields_)


def test_a_name_of_text_and_not_exactly_str_is_refused_as_a_field() -> None:
    class Text(str):
        __slots__ = ()

    with pytest.raises(TypeError, match="annotation keys must be strings"):
        made({Text("first"): int})


class Row(Struct):
    first: int
    third: int
    naïve: int
    名前: int
    last: int = 9


class KeywordOnlyRow(Struct, kw_only=True):
    first: int
    third: int
    naïve: int
    名前: int
    last: int = 9


class SeededRow(Struct):
    first: int
    third: int
    naïve: int
    名前: int
    seed: InitVar[int] = 0
    last: int = 9

    def __post_init__(self, seed: int) -> None:
        seeds.append(seed)


class RaisedRow(Struct, Exception):
    first: int
    third: int
    naïve: int
    名前: int
    last: int = 9


seeds: list[int] = []

ROWS = (Row, KeywordOnlyRow, SeededRow, RaisedRow)

GIVEN = {"first": 1, "third": 2, "naïve": 3, "名前": 4, "last": 5}


class Items(Mapping[str, int]):
    def __init__(self, pairs: list[tuple[str, int]]) -> None:
        self.pairs = pairs

    def __getitem__(self, key: str) -> int:
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def __len__(self) -> int:
        return len(self.pairs)

    def items(self) -> list[tuple[str, int]]:  # type: ignore[override]
        return self.pairs


def called(cls: type[Any], row: dict[str, int]) -> Any:
    return cls(**row)


def mapped(cls: type[Any], row: dict[str, int]) -> Any:
    return from_mapping(cls, row)


def mapped_from_items(cls: type[Any], row: dict[str, int]) -> Any:
    return from_mapping(cls, Items([*row.items()]))


def replaced(cls: type[Any], row: dict[str, int]) -> Any:
    return replace(cls(first=-1, third=-1, naïve=-1, 名前=-1), **row)


WAYS = (called, mapped, mapped_from_items, replaced)


def from_json(row: dict[str, int]) -> dict[str, int]:
    parsed: dict[str, int] = json.loads(json.dumps(row))

    assert all(name is not sys.intern(assembled(name)) for name in parsed)

    return parsed


def values_of(row: Any) -> dict[str, int]:
    return {name: getattr(row, name) for name in GIVEN}


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("cls", ROWS)
def test_names_from_json_bind_their_own_fields_in_every_order(
    cls: type[Any], way: Callable[[type[Any], dict[str, int]], Any]
) -> None:
    for names in itertools.permutations(GIVEN):
        assert values_of(way(cls, from_json({name: GIVEN[name] for name in names}))) == GIVEN


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("cls", ROWS)
def test_names_from_json_leave_a_missing_field_to_its_default(
    cls: type[Any], way: Callable[[type[Any], dict[str, int]], Any]
) -> None:
    given = {name: value for name, value in GIVEN.items() if name != "last"}

    assert values_of(way(cls, from_json(given))) == {**GIVEN, "last": 9}


@pytest.mark.parametrize("name", ["forth", "thir", "thirds", "naive", "名字", "名", "first\0", ""])
@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("cls", ROWS)
def test_a_name_from_json_that_only_resembles_a_field_is_refused(
    cls: type[Any], way: Callable[[type[Any], dict[str, int]], Any], name: str
) -> None:
    with pytest.raises(TypeError, match=f"^{cls.__name__}\\(\\) got an unexpected keyword argument '{name}'$"):
        way(cls, {**from_json(GIVEN), assembled(name): 6})


@pytest.mark.parametrize("name", [name for name in GIVEN if name != "last"])
@pytest.mark.parametrize("cls", ROWS)
def test_two_names_of_one_text_are_refused(cls: type[Any], name: str) -> None:
    refusal = f"^{cls.__name__}\\(\\) got multiple values for argument '{name}'$"

    with pytest.raises(TypeError, match=refusal):
        from_mapping(cls, Items([(name, 1), (assembled(name), 2)]))
    with pytest.raises(TypeError, match=refusal):
        from_mapping(cls, Items([(assembled(name), 1), (name, 2)]))


@pytest.mark.parametrize("cls", [Row, SeededRow, RaisedRow])
def test_a_name_from_json_for_a_field_given_by_position_is_refused(cls: type[Any]) -> None:
    with pytest.raises(TypeError, match="got multiple values for argument 'third'"):
        cls(1, 2, **from_json({"third": 3}))


@pytest.mark.parametrize("name", ["seed", assembled("seed")])
def test_an_init_var_is_found_by_its_text(name: str) -> None:
    seeds.clear()

    SeededRow(**from_json(GIVEN), **{name: 7})
    from_mapping(SeededRow, {**from_json(GIVEN), name: 7})
    replace(SeededRow(1, 2, 3, 4), **{name: 7})

    assert seeds == [7, 7, 0, 7]


class EqualToEverything(str):
    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        return True

    def __hash__(self) -> int:
        return 7


class EqualToNothing(str):
    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        return False

    def __hash__(self) -> int:
        return hash("third")


@pytest.mark.parametrize("kind", [EqualToEverything, EqualToNothing])
@pytest.mark.parametrize("cls", ROWS)
def test_a_str_subclass_names_the_field_of_its_text(cls: type[Any], kind: type[str]) -> None:
    whole = cls(first=1, third=2, naïve=3, 名前=4)

    assert values_of(replace(whole, **{kind("last"): 5})) == GIVEN
    assert values_of(from_mapping(cls, Items([(kind(name), value) for name, value in GIVEN.items()]))) == GIVEN
    with pytest.raises(TypeError, match="got an unexpected keyword argument 'other'"):
        replace(whole, **{kind("other"): 5})
    with pytest.raises(TypeError, match="got multiple values for argument 'first'"):
        from_mapping(cls, Items([(kind("first"), 1), (kind("first"), 2)]))


@pytest.mark.parametrize("kind", [EqualToEverything, EqualToNothing])
def test_args_hold_the_fields_that_a_str_subclass_names(kind: type[str]) -> None:
    pairs = [(kind(name), value) for name, value in GIVEN.items() if name != "last"]

    assert from_mapping(RaisedRow, Items(pairs)).args == (1, 2, 3, 4)


def test_args_hold_the_fields_that_a_dict_does_not_find() -> None:
    given = {EqualToNothing(name): value for name, value in GIVEN.items() if name != "last"}

    assert "first" not in given
    assert from_mapping(RaisedRow, given).args == (1, 2, 3, 4)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup is new in 3.11")
@pytest.mark.parametrize("own_init", [False, True])
@pytest.mark.parametrize("kind", [EqualToEverything, EqualToNothing])
@pytest.mark.parametrize(("name", "value"), [("message", "changed"), ("exceptions", [KeyError("changed")])])
def test_a_str_subclass_replaces_in_a_group_what_its_text_replaces(
    name: str, value: object, kind: type[str], own_init: bool
) -> None:
    class Grouped(Struct, ExceptionGroup):  # noqa: F821
        message: str
        exceptions: object  # type: ignore[assignment]

        if own_init:

            def __init__(self, message: str, exceptions: object) -> None:
                set_field(self, "message", message)
                set_field(self, "exceptions", exceptions)

    def seen(group: Grouped) -> tuple[object, ...]:
        members = BaseExceptionGroup.exceptions.__get__(group)  # type: ignore[attr-defined]  # noqa: F821

        return str(group), group.args, group.message, group.exceptions, members

    group = Grouped("original", [ValueError("original")])

    assert seen(replace(group, **{kind(name): value})) == seen(replace(group, **{name: value}))


@pytest.mark.parametrize("name", [None, 1 << 200, b"first", ("first",)])
@pytest.mark.parametrize("cls", [*ROWS, type("Empty", (Struct,), {})])
def test_a_name_that_is_no_str_is_refused(cls: type[Any], name: object) -> None:
    keywords: dict[Any, int] = {name: 1}

    with pytest.raises(TypeError, match="keywords must be strings"):
        cls.__call__(**keywords)


@pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup is new in 3.11")
def test_a_name_replaced_by_no_str_after_it_was_checked_is_not_read() -> None:
    class Grouped(Struct, ExceptionGroup):  # noqa: F821
        message: str
        exceptions: object  # type: ignore[assignment]

        def __init__(self, message: str, exceptions: object) -> None: ...

    class Replacing(str):
        __slots__ = ()

        def __hash__(self) -> int:
            pairs[1] = (None, 1)
            return str.__hash__(self)

    pairs: list[Any] = [(Replacing("message"), "text"), ("exceptions", [ValueError()])]

    assert from_mapping(Grouped, Items(pairs)).message == "text"
    assert pairs[1] == (None, 1)
