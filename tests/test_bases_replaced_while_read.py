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
def test_a_signature_read_from_an_instance_holds_the_class_that_the_instance_leaves() -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
from replaced_bases import print_whether_a_signature_read_from_an_instance_holds_its_class
print_whether_a_signature_read_from_an_instance_holds_its_class()
""", imports_test_helpers=True) == "(x: int) [True]"
