import pytest
from platforms import printed_by_a_fresh_interpreter, starts_a_subprocess

pytestmark = starts_a_subprocess

TABLES_THAT_ARE_NO_DICT = """
import collections
import copy
import copyreg
import salix

class WithItsOwnGet(dict):
    def get(self, cls, default=None):
        return own.get(cls, default)

class Refusing:
    def get(self, cls):
        raise LookupError(f"refused:{cls.__name__}")

own = {}
tables = {
    "ChainMap": lambda: collections.ChainMap({}, own),
    "UserDict": lambda: collections.UserDict(own),
    "a dict subclass with its own get": WithItsOwnGet,
    "a dict subclass": lambda: collections.defaultdict(lambda: 1 / 0, own),
    "a table that refuses": Refusing,
    "None": lambda: None,
}

class Plain:
    pass

class Point(salix.Struct):
    x: object = None

class Impostor(salix.Struct.__mro__[1], list):
    pass

def described(copier, value):
    try:
        copied = copier(value)
    except (AttributeError, LookupError) as refusal:
        return str(refusal)

    return copied if isinstance(copied, str) else type(copied).__name__

def print_copies():
    for copier in (copy.copy, copy.deepcopy):
        print(*(described(copier, kind()) for kind in (Plain, Point, Impostor)))
"""

ANSWERS = {
    **dict.fromkeys(
        ("ChainMap", "UserDict", "a dict subclass with its own get", "a dict subclass"), "registered registered registered"
    ),
    "a table that refuses": "refused:Plain refused:Point refused:Impostor",
    "None": " ".join(["'NoneType' object has no attribute 'get'"] * 3),
}


@pytest.mark.parametrize("first_use", (False, True), ids=("before_first_use", "after_first_use"))
@pytest.mark.parametrize("table", tuple(ANSWERS))
def test_a_dispatch_table_that_is_no_dict_is_asked_as_the_copy_module_asks_it(table: str, first_use: bool) -> None:
    lines = printed_by_a_fresh_interpreter(f"""{TABLES_THAT_ARE_NO_DICT}
if {first_use}:
    copy.copy(Point()), copy.deepcopy(Point())
copy.dispatch_table = tables[{table!r}]()
print_copies()
own.update({{kind: lambda value: (str, ("registered",)) for kind in (Plain, Point, Impostor)}})
copy.dispatch_table = tables[{table!r}]()
print_copies()
""").splitlines()

    assert lines == (
        ["Plain Point Impostor"] * 2 + [ANSWERS[table]] * 2
        if ANSWERS[table].startswith("registered")
        else [ANSWERS[table]] * 4
    )


@pytest.mark.parametrize("table", tuple(ANSWERS))
def test_a_dispatch_table_of_copyreg_that_is_no_dict_is_asked_as_the_copy_module_asks_it(table: str) -> None:
    lines = printed_by_a_fresh_interpreter(f"""{TABLES_THAT_ARE_NO_DICT}
import importlib
own.update({{kind: lambda value: (str, ("registered",)) for kind in (Plain, Point, Impostor)}})
copyreg.dispatch_table = tables[{table!r}]()
importlib.reload(copy)
print_copies()
""").splitlines()

    assert lines == [ANSWERS[table]] * 2
