import sys
from dataclasses import InitVar

import pytest

from salix import Struct, fields, to_dict


def assembled(name: str) -> str:
    return "".join([*name])


def made(names: tuple[str, ...]) -> type[Struct]:
    return type(Struct)(
        "Made", (Struct,), {"__module__": __name__, "__annotations__": {assembled(name): int for name in names}}
    )


FIRST_AND_SECOND = ("first", "second")


def test_a_class_made_at_runtime_holds_the_interned_names() -> None:
    cls = made(FIRST_AND_SECOND)

    assert assembled("first") is not sys.intern("first")
    for names in (cls._struct_fields_, tuple(to_dict(cls(1, 2))), tuple(field.name for field in fields(cls))):
        assert names == FIRST_AND_SECOND
        assert all(name is sys.intern(expected) for name, expected in zip(names, FIRST_AND_SECOND, strict=True))


def test_a_subclass_made_at_runtime_holds_the_interned_names_of_both() -> None:
    cls = type(Struct)(
        "Extended",
        (made(FIRST_AND_SECOND),),
        {"__module__": __name__, "__annotations__": {assembled("third"): int, assembled("seed"): InitVar[int]}},
    )

    assert cls._struct_fields_ == (*FIRST_AND_SECOND, "third")
    assert all(name is sys.intern(assembled(name)) for name in cls._struct_fields_)


def test_a_name_of_text_and_not_exactly_str_is_refused_as_a_field() -> None:
    class Text(str):
        __slots__ = ()

    with pytest.raises(TypeError, match="annotation keys must be strings"):
        type(Struct)("Made", (Struct,), {"__module__": __name__, "__annotations__": {Text("first"): int}})
