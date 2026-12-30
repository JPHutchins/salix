#include "successors.h"

static PyObject * salix_getter_type;

enum result successors_install(void) {
	PY_OWNED(salix, PyImport_ImportModule("salix"));
	salix_getter_type = salix == NULL ? NULL : PyObject_GetAttrString(salix, "Getter");

	return salix_getter_type == NULL ? RESULT_ERROR : RESULT_OK;
}

struct successors successors_from(PyObject * const function) {
	return (struct successors){
		.function = function,
		.is_getter = (PyObject *) Py_TYPE(function) == salix_getter_type,
	};
}

PyObject * getter_refuses(GetterObject const * const getter, PyObject * const item) {
	PyErr_Format(
		PyExc_TypeError,
		"the getter of '%.200s' does not apply to a '%.200s' object",
		getter->owner->tp_name,
		Py_TYPE(item)->tp_name
	);

	return NULL;
}
