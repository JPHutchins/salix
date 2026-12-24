"""parts.py <build>...: the split of a node into four parts, for the walk with a function and with a getter.

call: everything below the function's call (CPython).  attribute: the function's call minus that of `lambda node: node`.
iteration: the for loop around preorder (CPython).  helpers: other CPython functions that salix calls.  salix: its own."""
import json, pathlib, sys
HERE = pathlib.Path(__file__).parent
CALLS = ("PyObject_CallOneArg", "_PyFunction_Vectorcall'2", "_PyFunction_Vectorcall", "PyObject_Vectorcall", "PyVectorcall_Function", "_Py_CheckFunctionResult", "PyCallable_Check", "PyThreadState_Get")
def split(costs):
    into = {key: value for key, value in costs.items() if key.startswith("into salix:Preorder_next python:")}
    call = sum(value for key, value in into.items() if key.rsplit("python:", 1)[1] in CALLS)
    salix = sum(value for key, value in costs.items() if key.startswith("self salix:"))
    helpers = sum(into.values()) - call
    return dict(total=costs["total"], call=call, salix=salix, helpers=helpers, iteration=costs["total"] - call - salix - helpers)
for build in sys.argv[1:]:
    rows = json.loads((HERE / f"split-{build}.json").read_text())
    for row in rows:
        version, walker, children = row.split("|")
        if walker in ("function", "getter"):
            for part in ("leaf", "inner", "node"):
                mine = split(rows[row][part])
                bare = split(rows[f"{version}|bare|{children}"][part])["call"]
                print(f"{build:14}{row:26}{part:6}", *(f"{name} {value:6.1f}" for name, value in mine.items()),
                      f"attribute {mine['call'] - bare:5.1f}" if walker == "function" else "", f"loop {rows[f'{version}|loop|{children}'][part]['total']:7.1f}")
