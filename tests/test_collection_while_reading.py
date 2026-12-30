import builtins
import copy
import gc
import sys
import sysconfig
from collections.abc import Iterator
from typing import Any

import pytest
from platforms import printed_by_a_fresh_interpreter, starts_a_subprocess

from salix import Struct, field, from_mapping, replace, set_field

has_exception_groups = pytest.mark.skipif(sys.version_info < (3, 11), reason="ExceptionGroup exists from 3.11")

copies_the_stored_entries = pytest.mark.skipif(
    bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
    reason="a free-threaded build copies the dict through its own methods",
)


def outcomes(scenario: str) -> set[str]:
    return set(
        printed_by_a_fresh_interpreter(
            f"""
            import changed_by_a_collection as changed
            print(*sorted(changed.outcomes(lambda: changed.{scenario})), sep="\\n")
            """,
            imports_test_helpers=True,
            debugs_memory=True,
        ).split("\n")
    )


@starts_a_subprocess
@pytest.mark.parametrize(
    ("base", "change"),
    [
        ("object", "clear"),
        ("object", "grow"),
        ("Exception", "clear"),
        ("Exception", "grow"),
        pytest.param("ExceptionGroup", "clear", marks=has_exception_groups),
        pytest.param("ExceptionGroup", "grow", marks=has_exception_groups),
    ],
)
def test_a_dict_changed_by_a_collection_reaches_an_own_init_whole(base: str, change: str) -> None:
    assert outcomes(f"dict_given_to_an_own_init({change!r}, {base})") <= {
        "[False]",
        "[True]",
        "TypeError: Owner() missing required argument 'message'",
        "TypeError: Owner() got an unexpected keyword argument 'g0'",
    }


@starts_a_subprocess
@has_exception_groups
@pytest.mark.parametrize("kind", ["dict", "changed.OrderedDict"])
@pytest.mark.parametrize("change", ["clear", "replace"])
def test_the_fields_of_a_group_hold_what_its_own_init_gets(kind: str, change: str) -> None:
    assert outcomes(f"group_whose_own_init_compares({change!r}, {kind})") == {"[]"}


@starts_a_subprocess
@pytest.mark.parametrize("base", ["object", pytest.param("ExceptionGroup", marks=has_exception_groups)])
@pytest.mark.parametrize("change", ["clear", "grow"])
def test_an_ordered_dict_changed_by_a_collection_reaches_an_own_init_whole(base: str, change: str) -> None:
    assert outcomes(f"dict_given_to_an_own_init({change!r}, {base}, changed.OrderedDict)") <= {
        "[False]",
        "[True]",
        "TypeError: Owner() missing required argument 'message'",
        "TypeError: Owner() got an unexpected keyword argument 'g0'",
    }


@starts_a_subprocess
@copies_the_stored_entries
@pytest.mark.parametrize("change", ["values.clear()", "values.update(dict.fromkeys(values, 'new'))"])
@pytest.mark.parametrize("method", ["__hash__", "__eq__"])
@pytest.mark.parametrize("names", ["Key('x'), Key('y')", "'x', Key('y'), Key('z')"])
def test_an_own_init_gets_the_entries_from_before_a_key_changed_them(names: str, method: str, change: str) -> None:
    assert (
        printed_by_a_fresh_interpreter(
            f"""
            from collections import OrderedDict
            from salix import Struct, from_mapping, set_field

            def change():
                global armed

                if armed:
                    armed = False
                    {change}

            class Key(str):
                def __hash__(self):
                    if {method!r} == "__hash__":
                        change()

                    return 1

                def __eq__(self, other):
                    if {method!r} == "__eq__":
                        change()

                    return str(self) == str(other)

            class Point(Struct):
                given: list

                def __init__(self, **given):
                    set_field(self, "given", [*given.items()])

            armed = False
            values = OrderedDict({{name: "old" for name in [{names}]}})
            stored = [*values.items()]
            armed = True
            print(from_mapping(Point, values).given == stored, armed)
            """,
            debugs_memory=True,
        )
        == "True False"
    )


@copies_the_stored_entries
@pytest.mark.parametrize("base", ["Struct", pytest.param("ExceptionGroup", marks=has_exception_groups)])
def test_an_own_init_gets_what_a_dict_with_its_own_methods_stores(base: str) -> None:
    class Filtered(dict[str, object]):
        def __iter__(self) -> Iterator[str]:
            return iter(["message"])

        def __len__(self) -> int:
            return 0

        def __getitem__(self, name: str) -> object:
            return "read"

        def __missing__(self, name: str) -> object:
            return "missing"

        def keys(self) -> Any:
            return ["message"]

        def items(self) -> Any:
            return [("message", "read")]

    received: list[dict[str, object]] = []

    def __init__(self: Any, **given: object) -> None:
        received.append(given)

    stored = {"message": "stored", "exceptions": [ValueError()]}
    owner = type(Struct)(
        "Owner",
        (Struct,) if base == "Struct" else (vars(builtins)[base], Struct),
        {"__annotations__": {"message": str, "exceptions": list}, "__init__": __init__},
    )
    from_mapping(owner, Filtered(stored))

    assert received == [stored]


@starts_a_subprocess
@pytest.mark.parametrize("how", ["built", "mapped", "replaced"])
def test_the_args_of_an_exception_end_before_a_field_that_a_collection_deleted(
    how: str,
) -> None:
    assert outcomes(f"exception_whose_fields_are_deleted({how!r})") <= {
        "('a', 'b', 'c')",
        "('a',)",
    }


@starts_a_subprocess
def test_a_collection_finds_no_unfinished_args_of_an_exception() -> None:
    assert outcomes("exception_whose_unfinished_args_are_visible()") <= {
        "(('a', 'b', 'c', 'd'), [])",
        "(('a', 'b'), [])",
    }


@starts_a_subprocess
@has_exception_groups
def test_a_group_whose_first_field_a_collection_deleted_has_no_message() -> None:
    assert outcomes("group_whose_first_field_is_deleted()") <= {"given", ""}


@starts_a_subprocess
@has_exception_groups
@pytest.mark.parametrize("how", ["built", "mapped", "replaced"])
def test_a_group_takes_all_or_none_of_a_list_that_a_collection_cleared(
    how: str,
) -> None:
    assert outcomes(f"group_whose_list_is_cleared({how!r})") <= {"30", "0"}


@starts_a_subprocess
@has_exception_groups
def test_the_message_of_a_group_is_the_one_before_or_after_a_collection() -> None:
    assert outcomes("group_whose_message_is_replaced()") <= {
        "['before'] (1 sub-exception)",
        "after (1 sub-exception)",
    }


@starts_a_subprocess
@has_exception_groups
@pytest.mark.parametrize("field", ["message", "exceptions"])
def test_the_args_of_a_group_hold_a_field_as_it_was_before_or_after_a_collection(field: str) -> None:
    assert outcomes(f"group_whose_field_from_a_hook_is_replaced({field!r})") <= {
        "[ValueError('before')]",
        "[ValueError('after')]",
    }


@starts_a_subprocess
@has_exception_groups
def test_the_args_of_a_replaced_group_hold_the_exceptions_that_it_kept() -> None:
    assert outcomes("group_whose_kept_exceptions_are_replaced()") <= {
        "('m', [ValueError('before')])",
        "('m', [ValueError('after')])",
    }


@starts_a_subprocess
@pytest.mark.parametrize("change", ["clear", "grow"])
@pytest.mark.parametrize("how", ["replace", "copy", "deepcopy"])
def test_an_instance_dict_changed_by_a_collection_is_copied_whole(how: str, change: str) -> None:
    assert outcomes(f"instance_whose_dict_changes({how!r}, {change!r})") <= {
        "['first', 'second', '0']",
        "['0']",
        "['first', 'second', '5000']",
    }


@starts_a_subprocess
@pytest.mark.parametrize("how", ["copy", "deepcopy"])
def test_a_reduction_changed_by_a_collection_is_read_whole(how: str) -> None:
    assert outcomes(f"list_returned_by_reduce({how!r})") <= {
        "[1, 2]",
        "TypeError: _reconstruct() missing 2 required positional arguments: 'func' and 'args'",
    }


@starts_a_subprocess
@pytest.mark.parametrize("change", ["clear", "grow"])
def test_a_default_dict_changed_by_a_collection_is_copied_whole(change: str) -> None:
    assert outcomes(f"default_dict_that_changes({change!r})") <= {"(30, 30)", "(0, 0)", "(5030, 5030)"}


@starts_a_subprocess
@pytest.mark.parametrize("kind", ["list", "changed.ListThatLooksEmpty"])
@pytest.mark.parametrize("change", ["clear", "grow"])
def test_a_default_list_changed_by_a_collection_is_copied_whole(kind: str, change: str) -> None:
    assert outcomes(f"default_list_that_changes({change!r}, {kind})") <= {"30", "0", "5030"}


@starts_a_subprocess
@pytest.mark.parametrize("change", ["clear", "grow"])
def test_a_default_dict_that_looks_empty_is_copied_whole(change: str) -> None:
    assert outcomes(f"default_dict_that_looks_empty({change!r})") <= {"[(30, 30)]", "[(0, 0)]", "[(5030, 5030)]"}


@starts_a_subprocess
@pytest.mark.parametrize("frozen", [True, False])
def test_a_default_struct_whose_fields_a_collection_deletes_is_copied_from_live_values(frozen: bool) -> None:
    assert outcomes(f"default_struct_whose_fields_are_deleted(frozen={frozen})") == {"[]"}


@starts_a_subprocess
@pytest.mark.parametrize("how", ["replace", "fields", "to_dict"])
def test_a_class_freed_by_a_collection_is_read_to_the_end(how: str) -> None:
    names = [f"f{index}" for index in range(20)]

    assert outcomes(f"instance_whose_class_is_freed({how!r})") == {
        {
            "replace": f"Point({', '.join(f'{name}={index}' for index, name in enumerate(names))})",
            "fields": f"{names}",
            "to_dict": f"{dict(zip(names, range(20), strict=True))}",
        }[how]
    }


@starts_a_subprocess
@pytest.mark.parametrize(
    ("part", "change"),
    [
        ("annotations", "clear"),
        ("annotations", "grow"),
        ("namespace", "grow"),
        ("slots", "clear"),
        ("slots", "freed"),
    ],
)
def test_a_class_is_made_from_its_body_before_or_after_a_collection(part: str, change: str) -> None:
    assert outcomes(f"class_body_that_changes({part!r}, {change!r})") <= {
        "(20, 0, 20)",
        "(20, 5000, 20)",
        "TypeError: non-default field 'g0' follows a field with a default",
        "TypeError: __slots__ names 'f0', which is not a field of this class; "
        "a struct's fields are its slots, so salix would drop it -- declare it as a field, or drop __slots__",
    }


@starts_a_subprocess
def test_the_only_name_in_a_class_body_outlives_a_collection() -> None:
    assert outcomes("class_body_whose_only_slot_name_is_freed()") == {"('f0',)"}


@starts_a_subprocess
def test_the_names_of_a_class_body_outlive_their_own_iterator() -> None:
    assert (
        printed_by_a_fresh_interpreter(
            """
            from salix import Struct

            class Names(list):
                def __iter__(self):
                    namespace.pop("__slots__", None)
                    return iter(["x"])

            namespace = {"__annotations__": {"x": int}, "__slots__": Names(["x"])}
            print(type(Struct)("Made", (Struct,), namespace).__match_args__)
            """,
            debugs_memory=True,
        )
        == "('x',)"
    )


@pytest.mark.parametrize("enabled", [True, False])
def test_reading_leaves_the_collector_as_it_was(enabled: bool) -> None:
    class Base:
        pass

    class Point(Base, Struct):
        x: list[int] = field(default=[1])
        y: dict[str, int] = field(default={"a": 1})

    class Own(Struct):
        x: int

        def __init__(self, x: int) -> None:
            if x < 0:
                raise ValueError(x)

            set_field(self, "x", x)

    was_enabled = gc.isenabled()

    try:
        (gc.enable if enabled else gc.disable)()
        point = Point()
        vars(point)["note"] = [1]
        after = []

        for read in (
            Point,
            lambda: replace(point, x=[2]),
            lambda: copy.copy(point),
            lambda: copy.deepcopy(point),
            lambda: from_mapping(Own, {"x": 1}),
            lambda: type(Struct)("Made", (Struct,), {"__annotations__": {"x": int}, "__slots__": ["x"]}),
        ):
            read()
            after.append(gc.isenabled())

        with pytest.raises(ValueError, match="-1"):
            from_mapping(Own, {"x": -1})

        after.append(gc.isenabled())

        with pytest.raises(TypeError, match="__slots__ items must be strings"):
            type(Struct)("Made", (Struct,), {"__annotations__": {"x": int}, "__slots__": [1]})

        after.append(gc.isenabled())
    finally:
        (gc.enable if was_enabled else gc.disable)()

    assert after == [enabled] * 8
