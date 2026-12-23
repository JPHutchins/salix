import gc
import os
import subprocess
import sys
import sysconfig
from itertools import islice

import pytest
from platforms import starts_a_subprocess

import salix
from salix import (
    Getter,
    Struct,
    count_by,
    flat_tuple,
    getter,
    group_by,
    preorder,
    reachable,
)

IMPORT_CODE = (
    f"import sys\nsys.path[:] = {sys.path!r}\n"
    "from salix import Struct\n"
    "class ByOrder(Struct):\n"
    "    pass\n"
    "class ByEq(Struct):\n"
    "    a: int\n"
    "class Both(ByOrder, ByEq, eq=False):\n"
    "    b: int\n"
)


def run_in_subinterpreter(code):
    sub = pytest.importorskip("_xxsubinterpreters")
    interp = sub.create()

    try:
        sub.run_string(interp, code)
    finally:
        sub.destroy(interp)


def test_a_second_subinterpreter_import_is_refused_where_declared():
    """On 3.12 the module declares Py_MOD_MULTIPLE_INTERPRETERS_NOT_SUPPORTED,
    so the second import never happens. 3.13+ removed the Python-side
    subinterpreter API entirely, so nothing runs there."""

    sub = pytest.importorskip("_xxsubinterpreters")

    if not (3, 12) <= sys.version_info < (3, 13):
        pytest.skip("the refusing slot exists only on 3.12, and 3.13+ has no subinterpreter API")

    with pytest.raises(sub.RunFailedError, match="does not support"):
        run_in_subinterpreter(IMPORT_CODE)


def test_a_second_subinterpreter_import_does_not_corrupt_this_interpreter():
    """The binding cache lives in per-interpreter module state, so a second
    subinterpreter's import -- which re-runs the module exec, builds its own
    multi-base classes against its own cache, and frees it again at teardown
    -- leaves this interpreter's settle decisions intact: this eq=False
    multi-base record still hashes the way the record says."""

    pytest.importorskip("_xxsubinterpreters")

    if sys.version_info >= (3, 12):
        pytest.skip("the import is refused there; this path is 3.10/3.11")

    run_in_subinterpreter(IMPORT_CODE)

    class ByOrder(Struct):
        pass

    class ByEq(Struct):
        a: int

    class Both(ByOrder, ByEq, eq=False):
        b: int

    instance = Both(1, 2)

    assert Both.__hash__ is object.__hash__
    assert isinstance(hash(instance), int)


FUNCTIONS_CODE = (
    f"import sys\nsys.path[:] = {sys.path!r}\n"
    "from itertools import islice\n"
    "from salix import Getter, Struct, count_by, flat_tuple, getter, group_by, preorder, reachable\n"
    "class Node(Struct):\n"
    "    name: str\n"
    "Node.read = getter(Node, Node.name)\n"
    "assert Node.read(Node('a')) == 'a'\n"
    "assert type(Node.read) is Getter[Node, str].__origin__\n"
    "assert flat_tuple(Node.read, [Node('ab'), Node('c')]) == ('a', 'b', 'c')\n"
    "assert flat_tuple(lambda node: node.name, [Node('ab')]) == ('a', 'b')\n"
    "assert reachable({'a': 'b', 'b': 'a'}.__getitem__, 'a') == frozenset('ab')\n"
    "assert group_by(str.lower, 'aBA') == {'a': ('a', 'A'), 'b': ('B',)}\n"
    "assert count_by(Node.read, [Node('a')] * 5) == {'a': 5}\n"
    "assert ''.join(islice(preorder({'a': 'bc', 'b': 'c', 'c': ()}.__getitem__, 'a'), 5)) == 'abcc'\n"
)


def test_the_functions_over_fields_work_in_every_interpreter():
    if sys.version_info >= (3, 12):
        pytest.skip("the import is refused there")

    class Node(Struct):
        name: str

    read = getter(Node, Node.name)
    run_in_subinterpreter(FUNCTIONS_CODE)
    run_in_subinterpreter(FUNCTIONS_CODE)

    assert read(Node("a")) == "a"
    assert type(read) is Getter[Node, str].__origin__
    assert getter(Node, Node.name)(Node("b")) == "b"
    assert flat_tuple(read, [Node("ab"), Node("c")]) == ("a", "b", "c")
    assert reachable({"a": "b", "b": "a"}.__getitem__, "a") == frozenset("ab")
    assert group_by(str.lower, "aBA") == {"a": ("a", "A"), "b": ("B",)}
    assert count_by(read, [Node("a")] * 5) == {"a": 5}
    assert "".join(islice(preorder({"a": "bc", "b": "c", "c": ()}.__getitem__, "a"), 5)) == "abcc"


@starts_a_subprocess
def test_a_bare_import_exits_cleanly():
    """The module state is cleared in m_free when the module deallocates, and
    a bare interpreter reaches that deallocation -- the suite does not,
    because the classes it built keep the module alive. The crash that a
    wrong m_free argument produced only fired at that shutdown, so only this
    shape sees it."""

    package_parent = os.path.dirname(os.path.dirname(salix.__file__))
    existing = os.environ.get("PYTHONPATH")
    env = os.environ.copy()
    env["PYTHONPATH"] = package_parent if not existing else package_parent + os.pathsep + existing
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            f"import sys\nsys.path.insert(0, {package_parent!r})\n"
            f"import salix\nassert salix.__file__ == {salix.__file__!r}, salix.__file__",
        ],
        env=env,
        capture_output=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0


@pytest.mark.skipif(
    bool(sysconfig.get_config_var("Py_GIL_DISABLED")),
    reason="getrefcount is not a reliable probe without the GIL",
)
def test_settling_a_multi_base_class_leaks_no_module_reference():
    """The settle reaches its cache through the class's own type chain; that
    lookup must not hold a module reference beyond the build, or every
    multi-base class pins the module alive."""

    before = sys.getrefcount(salix)

    class ByOrder(Struct):
        pass

    class ByEq(Struct):
        a: int

    class Both(ByOrder, ByEq, eq=False):
        b: int

    del Both, ByOrder, ByEq
    gc.collect()

    assert sys.getrefcount(salix) == before
