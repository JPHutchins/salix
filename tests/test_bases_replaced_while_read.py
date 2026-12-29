import pytest
from platforms import (
    WITHOUT_CORE_DUMPS,
    printed_by_a_fresh_interpreter,
    starts_a_subprocess,
)


@starts_a_subprocess
def test_a_signature_holds_the_bases_that_a_key_replaces() -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
from replaced_bases import print_whether_a_signature_holds_the_bases
print_whether_a_signature_holds_the_bases()
""", imports_test_helpers=True) == "(x: int) [True]"


@starts_a_subprocess
@pytest.mark.parametrize("setter", ("__setattr__", "__delattr__"))
def test_a_class_build_holds_the_bases_that_a_key_replaces(setter: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
from replaced_bases import print_whether_a_class_build_holds_the_bases
print_whether_a_class_build_holds_the_bases({setter!r})
""", imports_test_helpers=True) == "Built(x=1) [True]"


@starts_a_subprocess
@pytest.mark.parametrize(
    ("walk", "answer"),
    (
        ("the search for an inherited __eq__", "Built"),
        ("the search for an inherited __ne__", "Built"),
        ("the search for a default", "Built"),
        ("the search for a ClassVar", "Built"),
        ("the class that rebinds a ClassVar", "Built.constant does not reach its ClassVar's value"),
        ("the search for the comparisons", "Built"),
        ("the search for a comparison in a body", "Built"),
        ("the owner of a __repr__", "Built"),
        ("the search for an __init__", "Built"),
        ("the search for the type that constructs", "Built"),
        (
            "the type that constructs",
            "a struct with fields cannot extend _struct.Struct without an __init__ of its own",
        ),
        ("the search for a __new__", "Built"),
        (
            "the owner of a __new__",
            "Before.__new__ cannot be used on a struct without an __init__ of its own",
        ),
    ),
)
def test_a_walk_of_a_class_build_holds_the_bases_that_a_key_replaces(walk: str, answer: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
from replaced_bases import print_whether_a_walk_holds_the_bases
print_whether_a_walk_holds_the_bases({walk!r})
""", imports_test_helpers=True) == f"{answer} [True]"


@starts_a_subprocess
def test_a_search_for_new_holds_bases_that_a_key_replaced_before() -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
from replaced_bases import print_whether_a_search_for_new_holds_bases_that_were_replaced_before
print_whether_a_search_for_new_holds_bases_that_were_replaced_before()
""", imports_test_helpers=True) == "Built() [True]"


@starts_a_subprocess
def test_a_class_build_holds_the_bases_that_a_metaclass_of_its_metaclass_replaces() -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
from replaced_bases import print_whether_a_metaclass_walk_holds_the_bases
print_whether_a_metaclass_walk_holds_the_bases()
""", imports_test_helpers=True) == "Built [True]"


@starts_a_subprocess
def test_a_class_build_holds_the_bases_that_their_comparison_replaces() -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
from replaced_bases import print_whether_a_comparison_holds_the_bases_of_an_unplanned_class
print_whether_a_comparison_holds_the_bases_of_an_unplanned_class()
""", imports_test_helpers=True) == "BuildsOnOtherBases.__new__ returned a struct class this call did not plan [True]"


@starts_a_subprocess
def test_a_signature_read_from_an_instance_holds_the_class_that_the_instance_leaves() -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
from replaced_bases import print_whether_a_signature_read_from_an_instance_holds_its_class
print_whether_a_signature_read_from_an_instance_holds_its_class()
""", imports_test_helpers=True) == "(x: int) [True]"
