#include <Python.h>

#include "../../owned.h"
#include "../../types.h"
#include "namespace.h"

static int defined_in_this_body(
	PyObject * qualname,
	PyObject * field_name,
	PyObject * class_name,
	PyObject * * spelling
);
static int names_this_body(PyObject * qualname, PyObject * class_name, PyObject * name);
static PyObject * unmangled(PyObject * class_name, PyObject * field_name);
static PyObject * qualname_of(PyObject * value);
static PyObject * qualname_direct(PyObject * value);

int binding_belongs_to_body(
	PyObject * const namespace,
	PyObject * const name,
	PyObject * const class_name,
	PyObject * * const spelling
) {
	PY_OWNED(bound, dict_value_ref(namespace, name));

	if (bound == NULL) {
		return PyErr_Occurred() ? -1 : 0;
	}

	if (
		PyObject_TypeCheck(bound, &PyProperty_Type) ||
		PyObject_TypeCheck(bound, &PyClassMethod_Type) ||
		PyObject_TypeCheck(bound, &PyStaticMethod_Type)
	) {
		return 1;
	}

	PY_OWNED(qualname, qualname_of(bound));

	if (qualname == NULL) {
		return PyErr_Occurred() ? -1 : 0;
	}

	return defined_in_this_body(qualname, name, class_name, spelling);
}

static int defined_in_this_body(
	PyObject * const qualname,
	PyObject * const field_name,
	PyObject * const class_name,
	PyObject * * const spelling
) {
	if (qualname == NULL || !PyUnicode_Check(qualname)) {
		return 0;
	}

	int const stored = names_this_body(qualname, class_name, field_name);

	if (stored != 0) {
		*spelling = stored == 1 ? Py_NewRef(field_name) : NULL;

		return stored;
	}

	PY_OWNED(source_name, unmangled(class_name, field_name));

	if (source_name == NULL) {
		return -1;
	}

	if (source_name == field_name) {
		return 0;
	}

	int const written = names_this_body(qualname, class_name, source_name);

	*spelling = written == 1 ? Py_NewRef(source_name) : NULL;

	return written;
}

static int names_this_body(
	PyObject * const qualname,
	PyObject * const class_name,
	PyObject * const name
) {
	PY_OWNED(own, PyUnicode_FromFormat("%U.%U", class_name, name));

	if (own == NULL) {
		return -1;
	}

	Py_ssize_t const length = PyUnicode_GET_LENGTH(qualname);
	Py_ssize_t const tail = PyUnicode_GET_LENGTH(own);
	Py_ssize_t const matched = PyUnicode_Tailmatch(qualname, own, 0, length, 1);

	if (matched <= 0) {
		return matched < 0 ? -1 : 0;
	}

	return length == tail || PyUnicode_ReadChar(qualname, length - tail - 1) == '.';
}

static PyObject * unmangled(PyObject * const class_name, PyObject * const field_name) {
	Py_ssize_t const class_length = PyUnicode_GET_LENGTH(class_name);
	Py_ssize_t leading = 0;

	while (leading < class_length && PyUnicode_ReadChar(class_name, leading) == '_') {
		++leading;
	}

	if (leading == class_length) {
		return Py_NewRef(field_name);
	}

	PY_OWNED(stripped, PyUnicode_Substring(class_name, leading, class_length));

	if (stripped == NULL) {
		return NULL;
	}

	PY_OWNED(prefix, PyUnicode_FromFormat("_%U__", stripped));

	if (prefix == NULL) {
		return NULL;
	}

	Py_ssize_t const mangled = PyUnicode_Tailmatch(field_name, prefix, 0, PY_SSIZE_T_MAX, -1);

	if (mangled < 0) {
		return NULL;
	}

	if (mangled == 0) {
		return Py_NewRef(field_name);
	}

	return PyUnicode_Substring(
		field_name,
		PyUnicode_GET_LENGTH(prefix) - 2,
		PyUnicode_GET_LENGTH(field_name)
	);
}

static PyObject * qualname_of(PyObject * const value) {
	PY_MOVABLE(direct, qualname_direct(value));

	if (direct != NULL || PyErr_Occurred()) {
		return py_move(&direct);
	}

	if (PyCallable_Check(value)) {
		return NULL;
	}

	PY_MOVABLE(func, PyObject_GetAttrString(value, "func"));

	if (func == NULL) {
		if (!PyErr_ExceptionMatches(PyExc_AttributeError)) {
			return NULL;
		}

		PyErr_Clear();

		return NULL;
	}

	return qualname_direct(func);
}

static PyObject * qualname_direct(PyObject * const value) {
	if (PyFunction_Check(value)) {
		return Py_XNewRef(((PyFunctionObject *) value)->func_qualname);
	}

	if (PyMethod_Check(value) || PyType_Check(value)) {
		return NULL;
	}

	PY_MOVABLE(qualname, PyObject_GetAttrString(value, "__qualname__"));

	if (qualname != NULL) {
		return py_move(&qualname);
	}

	if (!PyErr_ExceptionMatches(PyExc_AttributeError)) {
		return NULL;
	}

	PyErr_Clear();

	return NULL;
}
