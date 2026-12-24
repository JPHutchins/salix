import pytest
from platforms import (
    WITHOUT_CORE_DUMPS,
    printed_by_a_fresh_interpreter,
    starts_a_subprocess,
)

DEEP = ("__deepcopy__", "copy.deepcopy")


@starts_a_subprocess
@pytest.mark.parametrize(
    ("route", "call"),
    [
        (route, call)
        for route, calls in {
            "hash of a metaclass": (*DEEP, "default"),
            "dispatch of a list": (*DEEP, "default"),
            "dispatch of a bytearray": (*DEEP, "default"),
            "dispatch of a Struct": (*DEEP, "default"),
            "dispatch of a class that changes": (*DEEP, "default"),
            "memo of a list": DEEP,
            "memo of a class": DEEP,
            "replaced deepcopy": ("__deepcopy__",),
            "list": ("default",),
            "set": ("default",),
            "key of a dict": ("default",),
            "entry of a dict": ("default",),
        }.items()
        for call in calls
    ],
)
def test_a_copy_keeps_what_user_code_releases_during_a_lookup(route: str, call: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{WITHOUT_CORE_DUMPS}
from released_values import print_whether_the_value_was_kept
print_whether_the_value_was_kept({route!r}, {call!r})
""", imports_test_helpers=True) == "True"
