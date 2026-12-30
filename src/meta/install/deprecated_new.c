#include <Python.h>
#include <stdbool.h>

#include "install.h"
#include "../../fields/fields.h"
#include "../../owned.h"
#include "../../types.h"

static int runs_a_built_in_init(PyTypeObject * cls);
static int ends_at_a_built_in_new(PyObject * new_function);
static PyObject * function_in_closure(PyObject * function);
static bool is_a_built_in_new(PyObject * callable);
static int made_by_a_deprecation(PyObject * new_function);
static int is_marked_deprecated(PyObject * new_function);
static int is_nested_in(PyObject * decorator, PyObject * code);

int deprecation_covers_a_built_in(PyTypeObject * const cls, PyObject * const new_entry) {
	if (new_entry == NULL || !Py_IS_TYPE(new_entry, &PyStaticMethod_Type)) {
		return 0;
	}

	PY_OWNED(new_function, PyStaticMethod_Type.tp_descr_get(new_entry, NULL, (PyObject *) cls));
	int const covered = new_function != NULL ? ends_at_a_built_in_new(new_function) : -1;

	return covered == 1 ? runs_a_built_in_init(cls) : covered;
}

static int runs_a_built_in_init(PyTypeObject * const cls) {
	PY_OWNED(init, PyObject_GetAttrString((PyObject *) cls, "__init__"));

	return init != NULL ? Py_IS_TYPE(init, &PyWrapperDescr_Type) : -1;
}

static int ends_at_a_built_in_new(PyObject * const new_function) {
	PY_MOVABLE(reached, Py_NewRef(new_function));

	for (int followed = 0; followed < Py_GetRecursionLimit(); followed += 1) {
		int const deprecated = made_by_a_deprecation(reached);

		if (deprecated != 1) {
			return deprecated;
		}

		PyObject * const called = function_in_closure(reached);

		if (called == NULL) {
			return 0;
		}

		Py_SETREF(reached, called);

		if (is_a_built_in_new(reached)) {
			return 1;
		}
	}

	PyErr_SetString(PyExc_RecursionError, "a deprecated __new__ wraps too many others");

	return -1;
}

static PyObject * function_in_closure(PyObject * const function) {
	PyObject * const closure = PyFunction_GET_CLOSURE(function);

	for (Py_ssize_t i = 0; closure != NULL && i < PyTuple_GET_SIZE(closure); i += 1) {
		PY_MOVABLE(held, PyCell_Get(PyTuple_GET_ITEM(closure, i)));

		if (held != NULL && (PyFunction_Check(held) || is_a_built_in_new(held))) {
			return py_move(&held);
		}
	}

	return NULL;
}

static bool is_a_built_in_new(PyObject * const callable) {
	return (
		PyCFunction_Check(callable) &&
		PyCFunction_GET_SELF(callable) != NULL &&
		PyType_Check(PyCFunction_GET_SELF(callable))
	);
}

static int made_by_a_deprecation(PyObject * const new_function) {
	static char const * const decorating_modules[] = {"warnings", "typing_extensions"};
	int const marked = PyFunction_Check(new_function) ? is_marked_deprecated(new_function) : 0;

	if (marked != 1) {
		return marked;
	}

	PY_OWNED(code, Py_NewRef(PyFunction_GET_CODE(new_function)));

	for (size_t i = 0; i < Py_ARRAY_LENGTH(decorating_modules); i += 1) {
		PY_OWNED(decorator, module_attribute(decorating_modules[i], "deprecated"));
		int const nested = (
			decorator != NULL ? is_nested_in(decorator, code) :
			PyErr_Occurred() ? -1 :
			0
		);

		if (nested != 0) {
			return nested;
		}
	}

	return 0;
}

static int is_marked_deprecated(PyObject * const new_function) {
	PY_OWNED(attributes, Py_XNewRef(((PyFunctionObject *) new_function)->func_dict));

	if (attributes == NULL || PyDict_GET_SIZE(attributes) == 0) {
		return 0;
	}

	return dict_has_string(attributes, "__deprecated__");
}

static int is_nested_in(PyObject * const decorator, PyObject * const code) {
	PY_OWNED(call, optional_attribute(decorator, "__call__"));
	PY_OWNED(call_code, call != NULL ? optional_attribute(call, "__code__") : NULL);
	PY_OWNED(constants, call_code != NULL ? optional_attribute(call_code, "co_consts") : NULL);

	return (
		constants != NULL ? PySequence_Contains(constants, code) :
		PyErr_Occurred() ? -1 :
		0
	);
}
