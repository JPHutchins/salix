import sys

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


COPIES_THROUGH_SALIX = """
import copy
import importlib
import sys
import types
import salix

class Plain:
    pass

class Point(salix.Struct):
    x: object

def changed_deepcopy(value, memo=None):
    return "changed"

def registered(value):
    return str, ("registered",)

def attempted(operation):
    try:
        copied = operation()
    except AttributeError:
        return "AttributeError"

    return copied if isinstance(copied, str) else type(copied).__name__

def print_copies():
    print(
        attempted(lambda: Point(1).__copy__()),
        attempted(lambda: Point(1).__deepcopy__({})),
        attempted(lambda: Point(Plain()).__deepcopy__({}).x),
    )

class Lying(str):
    __hash__ = str.__hash__

    def __new__(cls, name):
        lying = super().__new__(cls, "~" + name)
        lying.name = name

        return lying

    def __hash__(self):
        return hash(self.name)

    def __eq__(self, other):
        return other == self.name

def through_a_subclass_of_the_module(name, value):
    copy.__class__ = type("Changed", (types.ModuleType,), {name: property(lambda module: value)})

def through_a_deletion(name, value):
    delattr(copy, name)
    print_copies()
    setattr(copy, name, value)

def through_clear(name, value):
    entries = {**vars(copy)}
    vars(copy).clear()
    print_copies()
    vars(copy).update({**entries, name: value})
    copy.__spec__ = entries["__spec__"]

changes = {
    "assigned": lambda name, value: setattr(copy, name, value),
    "through vars": lambda name, value: vars(copy).__setitem__(name, value),
    "through update": lambda name, value: vars(copy).update({name: value}),
    "through a key that only equals the name": lambda name, value: vars(copy).__setitem__(Lying(name), value),
    "through a subclass of the module": through_a_subclass_of_the_module,
    "deleted and assigned": through_a_deletion,
    "cleared and updated": through_clear,
}
"""

UNCHANGED = "Point Point Plain"


@pytest.mark.parametrize(
    ("name", "value", "after"),
    (
        ("dispatch_table", "{**copy.dispatch_table, Point: registered}", "registered registered AttributeError"),
        ("deepcopy", "changed_deepcopy", "Point Point changed"),
    ),
    ids=("dispatch_table", "deepcopy"),
)
@pytest.mark.parametrize(
    ("change", "between"),
    (
        ("assigned", {}),
        ("through vars", {}),
        ("through update", {}),
        ("through a key that only equals the name", {}),
        ("through a subclass of the module", {}),
        (
            "deleted and assigned",
            {"dispatch_table": "AttributeError AttributeError AttributeError", "deepcopy": "Point AttributeError AttributeError"},
        ),
        ("cleared and updated", dict.fromkeys(("dispatch_table", "deepcopy"), "AttributeError AttributeError AttributeError")),
    ),
    ids=lambda parameter: parameter if isinstance(parameter, str) else "",
)
def test_a_change_of_the_copy_module_after_the_first_copy_is_seen_and_so_is_the_change_back(
    name: str, value: str, after: str, change: str, between: dict[str, str]
) -> None:
    assert printed_by_a_fresh_interpreter(f"""{COPIES_THROUGH_SALIX}
print_copies()
before = copy.{name}
changes[{change!r}]({name!r}, {value})
print_copies()
copy.__class__ = types.ModuleType
copy.{name} = before
print_copies()
""").splitlines() == [UNCHANGED, *([between[name]] if between else []), after, UNCHANGED]


def test_a_reload_of_the_copy_module_after_the_first_copy_is_seen_and_so_is_the_change_back() -> None:
    assert printed_by_a_fresh_interpreter(f"""{COPIES_THROUGH_SALIX}
import copyreg
print_copies()
table, deepcopy = copyreg.dispatch_table, copy.deepcopy
copyreg.dispatch_table = {{**table, Point: registered}}
importlib.reload(copy)
print_copies()
copyreg.dispatch_table = table
importlib.reload(copy)
deepcopy.__code__ = changed_deepcopy.__code__
print_copies()
""").splitlines() == [UNCHANGED, "registered registered AttributeError", UNCHANGED]


def test_types_registered_in_the_dispatch_table_and_removed_from_it_after_the_first_copy_are_seen() -> None:
    assert printed_by_a_fresh_interpreter(f"""{COPIES_THROUGH_SALIX}
print_copies()
copy.dispatch_table[Point] = registered
print_copies()
copy.dispatch_table[Point] = None
print_copies()
del copy.dispatch_table[Point]
print_copies()
""").splitlines() == [UNCHANGED, "registered registered AttributeError", UNCHANGED, UNCHANGED]


def test_a_copy_module_that_is_no_module_is_looked_up_on_each_copy() -> None:
    assert printed_by_a_fresh_interpreter(f"""{COPIES_THROUGH_SALIX}
sys.modules["copy"] = types.SimpleNamespace(**vars(copy))
print_copies()
sys.modules["copy"].deepcopy = changed_deepcopy
print_copies()
sys.modules["copy"].dispatch_table = {{Point: registered}}
print_copies()
""").splitlines() == [UNCHANGED, "Point Point changed", "registered registered AttributeError"]


@pytest.mark.skipif(not hasattr(sys, "set_lazy_imports"), reason="imports can be lazy from 3.15")
def test_a_dispatch_table_that_python_has_not_imported_yet_is_no_known_dispatch_table() -> None:
    assert printed_by_a_fresh_interpreter(f"""
import sys
sys.modules.pop("copy", None)
sys.set_lazy_imports("all")
{COPIES_THROUGH_SALIX}
copy.copy
sys.set_lazy_imports("normal")
print(type(vars(copy)["dispatch_table"]).__name__)
print_copies()
copy.dispatch_table = {{Point: registered}}
print_copies()
""").splitlines() == ["lazy_import", UNCHANGED, "registered registered AttributeError"]


DICT_WATCHERS = """
import ctypes
import gc

noticed = []

@ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
def notice(event, watched, key, value):
    noticed.append(event)
    return 0

def take_every_free_watcher():
    taken = []
    try:
        while True:
            taken.append(ctypes.pythonapi.PyDict_AddWatcher(notice))
    except RuntimeError:
        return taken

def forget_the_modules_named_salix():
    for name in [name for name in sys.modules if name == "salix" or name.startswith("salix.")]:
        del sys.modules[name]
"""

watches_dicts = pytest.mark.skipif(sys.version_info < (3, 12), reason="Python has dict watchers from 3.12")


@watches_dicts
def test_changes_are_seen_when_no_dict_watcher_is_free() -> None:
    assert printed_by_a_fresh_interpreter(f"""{COPIES_THROUGH_SALIX}{DICT_WATCHERS}
print(len(take_every_free_watcher()) > 0)
print_copies()
copy.deepcopy = changed_deepcopy
print_copies()
copy.dispatch_table = {{Point: registered}}
print_copies()
""").splitlines() == ["True", UNCHANGED, "Point Point changed", "registered registered AttributeError"]


@watches_dicts
def test_a_freed_salix_module_gives_its_dict_watcher_back_and_a_second_one_still_sees_changes() -> None:
    assert printed_by_a_fresh_interpreter(f"""{COPIES_THROUGH_SALIX}{DICT_WATCHERS}
print_copies()
First = Point
forget_the_modules_named_salix()
import salix

class Point(salix.Struct):
    x: object

print_copies()
del First
gc.collect()
taken = take_every_free_watcher()
copy.unrelated = 1
print(len(taken) > 0, noticed)
for watcher in taken:
    ctypes.pythonapi.PyDict_ClearWatcher(watcher)
for _ in range(20):
    forget_the_modules_named_salix()
    import salix
    copy.copy(type("Later", (salix.Struct,), {{}})())
    del salix
forget_the_modules_named_salix()
gc.collect()
print(len(take_every_free_watcher()) == len(taken))
copy.deepcopy = changed_deepcopy
print_copies()
""").splitlines() == [UNCHANGED, UNCHANGED, "True []", "True", "Point Point changed"]


@watches_dicts
@pytest.mark.parametrize(
    "patch",
    (
        "copy.deepcopy = make_wrapper(Point)",
        "copy.dispatch_table = {**copy.dispatch_table, Point: make_wrapper(Point)}",
    ),
    ids=("deepcopy", "dispatch_table"),
)
def test_a_patch_during_the_first_copy_keeps_neither_salix_nor_a_dict_watcher(patch: str) -> None:
    assert printed_by_a_fresh_interpreter(f"""{COPIES_THROUGH_SALIX}{DICT_WATCHERS}
import weakref

def make_wrapper(kept):
    return lambda value, memo=None: (kept, (1,))

free = take_every_free_watcher()
for watcher in free:
    ctypes.pythonapi.PyDict_ClearWatcher(watcher)
undone = {{name: getattr(copy, name) for name in ("deepcopy", "dispatch_table")}}
{patch}
patched = weakref.ref(copy.deepcopy if copy.deepcopy is not undone["deepcopy"] else copy.dispatch_table[Point])
copy.copy(Point(1))
vars(copy).update(undone)
print(len(take_every_free_watcher()) == len(free))
forget_the_modules_named_salix()
del salix, Point
gc.collect()
print(patched())
""").splitlines() == ["True", "None"]


@watches_dicts
def test_a_salix_module_that_starts_after_a_change_takes_no_dict_watcher() -> None:
    assert printed_by_a_fresh_interpreter(f"""{COPIES_THROUGH_SALIX}{DICT_WATCHERS}
copy.copy(Point(1))
undone, copy.deepcopy = copy.deepcopy, changed_deepcopy
copy.deepcopy = undone
free = take_every_free_watcher()
for watcher in free:
    ctypes.pythonapi.PyDict_ClearWatcher(watcher)
First = Point
forget_the_modules_named_salix()
import salix

class Point(salix.Struct):
    x: object

print_copies()
print(len(take_every_free_watcher()) == len(free))
""").splitlines() == [UNCHANGED, "True"]
