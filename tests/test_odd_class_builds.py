import pytest
from odd_class_builds import NO_CLASSES
from platforms import (
    WITHOUT_CORE_DUMPS,
    printed_by_a_fresh_interpreter,
    starts_a_subprocess,
)


@starts_a_subprocess
@pytest.mark.parametrize("no_class", NO_CLASSES)
def test_a_base_that_is_no_class_gets_the_refusal_of_python(no_class: str) -> None:
    assert printed_by(f"print_whether_python_refuses_alike({no_class!r})") == "True True True"


@starts_a_subprocess
@pytest.mark.parametrize("metaclass_new", ("build_from_the_classes", "answer_with_a_number"))
def test_a_base_that_is_no_class_is_refused_when_a_metaclass_drops_it(metaclass_new: str) -> None:
    assert (
        printed_by(f"print_the_refusals_when_a_metaclass_drops_the_odd_base(odd_class_builds.{metaclass_new})")
        == "TypeError: bases must be types\nTypeError: bases must be types"
    )


@starts_a_subprocess
@pytest.mark.parametrize(
    ("odd_build", "answer"),
    (
        ("a_comparison_holds_the_name", "Renamed [True]"),
        ("a_build_holds_the_metaclass_of_a_base", "Built [True]"),
        ("a_build_holds_the_metaclass_that_python_hands_it", "Built [True]"),
        ("a_refusal_holds_the_metaclass_that_python_hands_over", "TypeError: bases must be types [True]"),
        ("a_build_holds_a_method_that_its_namespace_drops", "from the namespace"),
    ),
)
def test_a_class_build_holds_what_user_code_drops(odd_build: str, answer: str) -> None:
    assert printed_by(f"print_whether_{odd_build}()") == answer


@starts_a_subprocess
@pytest.mark.parametrize(
    ("key", "shown"),
    (("5", "5"), ("odd_class_builds.TextWithoutRepresentation('x')", "'x'")),
)
def test_a_field_without_an_annotation_is_refused_under_any_key(key: str, shown: str) -> None:
    assert (
        printed_by(f"print_the_refusal_of_a_field_under({key})")
        == f"TypeError: {shown} is bound to field(), so it needs an annotation that makes it a field"
    )


@starts_a_subprocess
@pytest.mark.parametrize("given", ("type(Struct), 'Built', (Struct,), {}", "field"))
def test_a_keyword_that_is_a_number_is_refused(given: str) -> None:
    assert (
        printed_by(f"print_the_refusal_of_a_number_as_a_keyword({given})")
        == "keywords must be strings"
    )


def printed_by(call: str) -> str:
    return printed_by_a_fresh_interpreter(
        f"{WITHOUT_CORE_DUMPS}\nimport odd_class_builds\nfrom salix import Struct, field\nodd_class_builds.{call}\n",
        imports_test_helpers=True,
        debugs_memory=True,
    )
