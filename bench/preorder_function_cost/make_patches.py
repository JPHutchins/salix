"""make_patches.py <trees folder>: one tree per patch, from the tree "base" beside it, and patches/<name>.patch."""
import pathlib, shutil, subprocess, sys
TREES, HERE = pathlib.Path(sys.argv[1]), pathlib.Path(__file__).parent

DISPATCH = ("""		Py_IS_TYPE(
			children,
			&Getter_Type
		) || PyFunction_Check(children) ? read_or_call(children, item) :
""", """		Py_IS_TYPE(children, &Getter_Type) ? getter_read((GetterObject const *) children, item) :
		PyFunction_Check(children) ? PyObject_CallOneArg(children, item) :
""")
VECTORCALL = [
    (DISPATCH[0], DISPATCH[1].replace("PyObject_CallOneArg", "call_function")),
    ("static PyObject * call_within_the_recursion_limit(PyObject * function, PyObject * item);\n",
     "static PyObject * call_function(PyObject * function, PyObject * item);\nstatic PyObject * call_within_the_recursion_limit(PyObject * function, PyObject * item);\n"),
    ("static PyObject * call_within_the_recursion_limit(\n", """static PyObject * call_function(PyObject * const function, PyObject * const item) {
	return ((PyFunctionObject const *) function)->vectorcall(
		function,
		(PyObject * const[]){item},
		1,
		NULL
	);
}

static PyObject * call_within_the_recursion_limit(
"""),
]
MOVES = [
    ("static enum result append_level(PreorderObject * walk, PyObject * parent, PyObject * found);",
     "static enum result append_level(PreorderObject * walk, PyObject * * parent, PyObject * * found);"),
    ("	PY_OWNED(latest, py_move(&walk->latest));", "	PY_MOVABLE(latest, py_move(&walk->latest));"),
    ("	PY_OWNED(found, children_of(walk->children, latest));", "	PY_MOVABLE(found, children_of(walk->children, latest));"),
    ("append_level(walk, latest, found)", "append_level(walk, &latest, &found)"),
    ("	PyObject * const parent,\n	PyObject * const found\n) {\n	PY_OWNED(\n		items,\n		PyTuple_CheckExact(found) || PyList_CheckExact(found) ? Py_NewRef(found) :\n		PyObject_GetIter(found)\n",
     "	PyObject * * const parent,\n	PyObject * * const found\n) {\n	PY_MOVABLE(\n		items,\n		PyTuple_CheckExact(*found) || PyList_CheckExact(*found) ? py_move(found) :\n		PyObject_GetIter(*found)\n"),
    ("		.parent = Py_NewRef(parent),\n		.items = Py_NewRef(items),", "		.parent = py_move(parent),\n		.items = py_move(&items),"),
]
BORROWED = [
    ("	PyObject * latest;\n", "	PyObject * latest;\n	PyObject * latest_in_tuple;\n"),
    ("	walk->latest = NULL;\n", "	walk->latest = NULL;\n	walk->latest_in_tuple = NULL;\n"),
    ("static bool is_empty(PyObject * found);\n", "static enum result open_level_of(PreorderObject * walk, PyObject * latest);\nstatic bool is_empty(PyObject * found);\nstatic bool reads_a_tuple(PreorderObject const * walk);\n"),
    ("	walk->latest = Py_XNewRef(item);\n\n	return item;\n", """	if (item != NULL && reads_a_tuple(walk)) {
		walk->latest_in_tuple = item;
	} else {
		walk->latest = Py_XNewRef(item);
	}

	return item;
"""),
    ("""	PY_OWNED(latest, py_move(&walk->latest));

	if (latest == NULL) {
		return RESULT_OK;
	}

	PY_OWNED(found""", """	if (walk->latest_in_tuple != NULL) {
		return open_level_of(walk, py_move(&walk->latest_in_tuple));
	}

	PY_OWNED(latest, py_move(&walk->latest));

	return latest == NULL ? RESULT_OK : open_level_of(walk, latest);
}

static bool reads_a_tuple(PreorderObject const * const walk) {
	return walk->size > 0 && PyTuple_CheckExact(walk->levels[walk->size - 1].items);
}

static enum result open_level_of(PreorderObject * const walk, PyObject * const latest) {
	PY_OWNED(found"""),
    ("static void release_all(PreorderObject * const walk) {\n", "static void release_all(PreorderObject * const walk) {\n	walk->latest_in_tuple = NULL;\n\n"),
]
COLD = [("static enum result append_level(PreorderObject * walk, PyObject * parent, PyObject * found);",
         "__attribute__((noinline)) static enum result append_level(\n	PreorderObject * walk,\n	PyObject * parent,\n	PyObject * found\n);")]
# UNSAFE probes: what a hold or a check costs at most. Never to be built for use.
UNHELD = [("	PY_OWNED(held, Py_NewRef(self));\n", "")]
UNCHECKED = [("	if (!started_running(walk)) {", "	if (false && !started_running(walk)) {"), ("	stop_running(walk);\n\n	return item;", "	(void) stop_running;\n\n	return item;")]
UNOWNED = [("	walk->latest = Py_XNewRef(item);", "	walk->latest = item;"),
           ("	PY_OWNED(latest, py_move(&walk->latest));", "	PyObject * const latest = py_move(&walk->latest);"),
           ("	Py_CLEAR(walk->latest);", "	walk->latest = NULL;"), ("	Py_VISIT(walk->latest);\n", ""),
           ("		walk->root != NULL ? py_move(&walk->root) :", "		walk->root != NULL ? Py_NewRef(py_move(&walk->root)) :")]
PATCHES = {"unsafe-unheld": VECTORCALL + UNHELD, "unsafe-unchecked": VECTORCALL + UNCHECKED, "unsafe-unowned": VECTORCALL + UNOWNED,
           "unsafe-all": VECTORCALL + UNHELD + UNCHECKED + UNOWNED, "dispatch": [DISPATCH], "vectorcall": VECTORCALL, "moves": MOVES, "borrowed": BORROWED, "outofline": COLD,
           "vectorcall-moves": VECTORCALL + MOVES, "vectorcall-borrowed": VECTORCALL + BORROWED}
for name, edits in PATCHES.items():
    tree = TREES / name
    shutil.rmtree(tree, ignore_errors=True)
    shutil.copytree(TREES / "base", tree)
    source = tree / "src/preorder.c"
    text = source.read_text()
    for old, new in edits:
        assert text.count(old) == 1, (name, text.count(old), old)
        text = text.replace(old, new)
    source.write_text(text)
    patch = subprocess.run(["diff", "-u", "--label", "a/src/preorder.c", "--label", "b/src/preorder.c", TREES / "base/src/preorder.c", source], capture_output=True, text=True).stdout
    (HERE / f"patches/{name}.patch").write_text(patch)
    print(name, "+", sum(l.startswith("+") and not l.startswith("+++") for l in patch.splitlines()), "-", sum(l.startswith("-") and not l.startswith("---") for l in patch.splitlines()))
