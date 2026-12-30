#include <Python.h>

#include "deepcopy.h"
#include "../../owned.h"
#include "../../result.h"
#include "../../types.h"

static PyObject * optional_table(PyObject * const copy_module, char const * const name) {
	PyObject * const found = optional_attribute(copy_module, name);

	return found != NULL || PyErr_Occurred() ? found : Py_NewRef(Py_None);
}

#ifdef SALIX_AVOIDS_THE_LOCK_OF_ATOMIC_TYPES
enum { VALUE_TYPE_COUNT = 6, NOT_EVERY_VALUE_TYPE = -1 };

static bool is_value_type(PyObject * cls);

static bool known_to_be_atomic(PyObject * const tables, PyObject * const cls) {
	if (!is_value_type(cls)) {
		return false;
	}

	Py_ssize_t const count = PyLong_AsSsize_t(PyTuple_GET_ITEM(tables, DEEPCOPY_ATOMIC_TYPE_COUNT));

	return (
		count != NOT_EVERY_VALUE_TYPE &&
		PySet_GET_SIZE(PyTuple_GET_ITEM(tables, DEEPCOPY_ATOMIC_TYPES)) == count
	);
}

static PyObject * atomic_type_count(PyObject * const atomic_types) {
	PY_OWNED(
		listed,
		PySet_CheckExact(atomic_types) ? PySequence_List(atomic_types) : PyList_New(0)
	);

	if (listed == NULL) {
		return NULL;
	}

	Py_ssize_t value_types = 0;

	for (Py_ssize_t i = 0; i < PyList_GET_SIZE(listed); i += 1) {
		value_types += is_value_type(PyList_GET_ITEM(listed, i));
	}

	return PyLong_FromSsize_t(
		value_types == VALUE_TYPE_COUNT ? PyList_GET_SIZE(listed) :
		NOT_EVERY_VALUE_TYPE
	);
}

static bool is_value_type(PyObject * const cls) {
	return (
		cls == (PyObject *) &PyLong_Type ||
		cls == (PyObject *) &PyUnicode_Type ||
		cls == (PyObject *) &PyFloat_Type ||
		cls == (PyObject *) &PyBool_Type ||
		cls == (PyObject *) &PyBytes_Type ||
		cls == (PyObject *) Py_TYPE(Py_None)
	);
}
#else
static bool known_to_be_atomic(PyObject * const tables, PyObject * const cls) {
	return false;
}
#endif

static PyObject * deepcopy_tables_build(PyObject * const copy_module, PyObject * const deepcopy) {
	static char const * const names[] = {
		[DEEPCOPY_DISPATCH] = "_deepcopy_dispatch",
		[DEEPCOPY_ATOMIC_TYPES] = "_atomic_types",
		[DEEPCOPY_ATOMIC_COPIER] = "_deepcopy_atomic",
		[DEEPCOPY_LIST] = "_deepcopy_list",
		[DEEPCOPY_DICT] = "_deepcopy_dict",
		[DEEPCOPY_REDUCTORS] = "dispatch_table",
	};
	PY_MOVABLE(tables, PyTuple_New(DEEPCOPY_TABLE_COUNT));

	if (tables == NULL) {
		return NULL;
	}

	for (enum deepcopy_table entry = DEEPCOPY_DISPATCH; entry < DEEPCOPY_TABLE_COUNT; entry += 1) {
		PyObject * const found = optional_table(copy_module, names[entry]);

		if (found == NULL) {
			return NULL;
		}

		PyTuple_SET_ITEM(tables, entry, found);
	}

	PyObject * const atomic_types = PyTuple_GET_ITEM(tables, DEEPCOPY_ATOMIC_TYPES);

#ifdef SALIX_AVOIDS_THE_LOCK_OF_ATOMIC_TYPES
	PyObject * const count = atomic_type_count(atomic_types);

	if (count == NULL) {
		return NULL;
	}

	PyTuple_SET_ITEM(tables, DEEPCOPY_ATOMIC_TYPE_COUNT, count);
#endif

	PyObject * const list_copier = PyTuple_GET_ITEM(tables, DEEPCOPY_LIST);
	PyObject * const list_copier_defaults = (
		PyFunction_Check(list_copier) ? PyFunction_GET_DEFAULTS(list_copier) :
		NULL
	);
	bool const mirrorable = (
		list_copier_defaults != NULL &&
		PyTuple_GET_SIZE(list_copier_defaults) == 1 &&
		PyTuple_GET_ITEM(list_copier_defaults, 0) == deepcopy &&
		PyDict_CheckExact(PyTuple_GET_ITEM(tables, DEEPCOPY_DISPATCH)) &&
		(atomic_types == Py_None || PyAnySet_CheckExact(atomic_types))
	);

	PyTuple_SET_ITEM(tables, DEEPCOPY_FUNCTION, Py_NewRef(mirrorable ? deepcopy : Py_None));

	return py_move(&tables);
}

PyObject * borrowed_deepcopy_tables(struct salix_state state[static 1], PyObject * const deepcopy) {
	if (published(&state->deepcopy_tables) == NULL) {
		PY_OWNED(copy_module, PyImport_ImportModule("copy"));
		PY_OWNED(built, copy_module != NULL ? deepcopy_tables_build(copy_module, deepcopy) : NULL);

		if (built == NULL) {
			return NULL;
		}

		publish_if_first(&state->deepcopy_tables, built);
	}

	return published(&state->deepcopy_tables);
}

PyObject * remembered(PyObject * const memo, PyObject * const value) {
	PY_OWNED(key, PyLong_FromVoidPtr(value));

	return key != NULL ? memo_entry(memo, key) : NULL;
}

static enum result keep_alive(PyObject * const memo, PyObject * const original) {
	PY_OWNED(key, PyLong_FromVoidPtr(memo));
	PY_OWNED(kept, key != NULL ? dict_value_ref(memo, key) : NULL);

	if (kept == NULL && PyErr_Occurred()) {
		return RESULT_ERROR;
	}

	if (kept != NULL && PyList_CheckExact(kept)) {
		return PyList_Append(kept, original) == 0 ? RESULT_OK : RESULT_ERROR;
	}

	if (kept != NULL) {
		PY_OWNED(appended, PyObject_CallMethod(kept, "append", "O", original));

		return appended != NULL ? RESULT_OK : RESULT_ERROR;
	}

	PY_OWNED(fresh, PyList_New(1));

	if (fresh == NULL) {
		return RESULT_ERROR;
	}

	PyList_SET_ITEM(fresh, 0, Py_NewRef(original));

	return PyDict_SetItem(memo, key, fresh) == 0 ? RESULT_OK : RESULT_ERROR;
}

enum deep_route route_of(PyObject * const tables, PyObject * const value) {
	PY_OWNED(cls, Py_NewRef((PyObject *) Py_TYPE(value)));

	if (known_to_be_atomic(tables, cls)) {
		return DEEP_ROUTE_ATOMIC;
	}

	PyObject * const atomic_types = PyTuple_GET_ITEM(tables, DEEPCOPY_ATOMIC_TYPES);
	int const atomic = atomic_types != Py_None ? PySet_Contains(atomic_types, cls) : 0;

	if (atomic != 0) {
		return atomic > 0 ? DEEP_ROUTE_ATOMIC : DEEP_ROUTE_ERROR;
	}

	PY_OWNED(copier, dict_value_ref(PyTuple_GET_ITEM(tables, DEEPCOPY_DISPATCH), cls));

	return (
		copier == NULL && PyErr_Occurred() ? DEEP_ROUTE_ERROR :
		copier == NULL || copier == Py_None ? (
			PyType_Check(value) ? DEEP_ROUTE_ITSELF :
			DEEP_ROUTE_COPY_MODULE
		) :
		copier == PyTuple_GET_ITEM(tables, DEEPCOPY_ATOMIC_COPIER) ? DEEP_ROUTE_ITSELF :
		copier != PyTuple_GET_ITEM(tables, DEEPCOPY_LIST) ? DEEP_ROUTE_COPY_MODULE :
		PyList_CheckExact(value) ? DEEP_ROUTE_LIST :
		DEEP_ROUTE_COPY_MODULE
	);
}

static PyObject * deep_element(
	PyObject * const tables,
	PyObject * const memo,
	PyObject * const value,
	enum deep_route const route
) {
	PY_MOVABLE(found, route == DEEP_ROUTE_ITSELF ? remembered(memo, value) : NULL);

	if (found != NULL || PyErr_Occurred()) {
		return py_move(&found);
	}

	switch (route_keeps_identity(route)) {
		case KEEPS_IDENTITY_ERROR:
			return NULL;
		case KEEPS_IDENTITY_PROVEN:
			return Py_NewRef(value);
		case KEEPS_IDENTITY_UNPROVEN:
			break;
	}

	return PyObject_CallFunctionObjArgs(
		PyTuple_GET_ITEM(tables, DEEPCOPY_FUNCTION),
		value,
		memo,
		NULL
	);
}

static enum result deep_elements(
	PyObject * const tables,
	PyObject * const memo,
	PyObject * const elements,
	PyObject * const copied
) {
	for (;;) {
		PY_OWNED(element, PyIter_Next(elements));

		if (element == NULL) {
			return PyErr_Occurred() ? RESULT_ERROR : RESULT_OK;
		}

		PY_OWNED(deep, deep_element(tables, memo, element, route_of(tables, element)));

		if (deep == NULL || PyList_Append(copied, deep) < 0) {
			return RESULT_ERROR;
		}
	}
}

static PyObject * deep_list(
	PyObject * const tables,
	PyObject * const memo,
	PyObject * const value
) {
	PY_OWNED(key, PyLong_FromVoidPtr(value));
	PY_MOVABLE(copied, PyList_New(0));

	if (key == NULL || copied == NULL || PyDict_SetItem(memo, key, copied) < 0) {
		return NULL;
	}

	PY_OWNED(elements, PyObject_GetIter(value));

	return (
		(
			elements != NULL &&
			deep_elements(tables, memo, elements, copied) == RESULT_OK &&
			PyDict_SetItem(memo, key, copied) == 0 &&
			keep_alive(memo, value) == RESULT_OK
		) ? py_move(&copied) :
		NULL
	);
}

PyObject * deep_value(
	PyObject * const deepcopy,
	PyObject * const mirrored,
	PyObject * const memo,
	PyObject * const value
) {
	PY_MOVABLE(held, Py_NewRef(value));

	if (mirrored == NULL) {
		return PyObject_CallFunctionObjArgs(deepcopy, held, memo, NULL);
	}

	enum deep_route const route = route_of(mirrored, held);

	switch (route) {
		case DEEP_ROUTE_ERROR:
			return NULL;
		case DEEP_ROUTE_ATOMIC:
			return py_move(&held);
		case DEEP_ROUTE_ITSELF:
		case DEEP_ROUTE_COPY_MODULE:
			return deep_element(mirrored, memo, held, route);
		case DEEP_ROUTE_LIST:
			break;
	}

	PY_MOVABLE(found, remembered(memo, held));

	return found != NULL || PyErr_Occurred() ? py_move(&found) : deep_list(mirrored, memo, held);
}

#ifdef TESTING

#	include "../../testing.h"

static void test_a_function_the_list_copier_does_not_recurse_through_is_not_mirrored(void) {
	PyObject * const copy_module = PyImport_ImportModule("copy");
	PyObject * const shallow = PyObject_GetAttrString(copy_module, "copy");
	PyObject * const tables = deepcopy_tables_build(copy_module, shallow);

	TEST_ASSERT_NOT_NULL(tables);
	TEST_ASSERT_EQUAL_PTR(Py_None, PyTuple_GET_ITEM(tables, DEEPCOPY_FUNCTION));

	Py_DECREF(tables);
	Py_DECREF(shallow);
	Py_DECREF(copy_module);
}

void mirror_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_a_function_the_list_copier_does_not_recurse_through_is_not_mirrored);
}

#endif
