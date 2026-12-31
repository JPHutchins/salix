#pragma once

#include <Python.h>
#include <stdbool.h>
#include <stddef.h>

#if PY_VERSION_HEX >= 0x030B0000
struct group_layout_with_excs_str {
	PyException_HEAD
	PyObject * msg;
	PyObject * excs;
	PyObject * excs_str;
};

static_assert(
	offsetof(PyBaseExceptionGroupObject, excs) == offsetof(struct group_layout_with_excs_str, excs)
);
static_assert(
	sizeof(PyBaseExceptionGroupObject) == offsetof(struct group_layout_with_excs_str, excs_str) ||
	sizeof(PyBaseExceptionGroupObject) == sizeof(struct group_layout_with_excs_str)
);
#endif

static inline bool group_layout_has_excs_str(void) {
#if PY_VERSION_HEX >= 0x030B0000
	return ((PyTypeObject *) PyExc_BaseExceptionGroup)->tp_basicsize ==
		(Py_ssize_t) sizeof(struct group_layout_with_excs_str);
#endif

	return false;
}

static inline PyObject * * group_excs_str_slot(PyObject * const group) {
#if PY_VERSION_HEX >= 0x030B0000
	if (group_layout_has_excs_str()) {
		return &((struct group_layout_with_excs_str *) group)->excs_str;
	}
#endif

	return NULL;
}

static inline PyObject * group_excs_str(PyObject * const source) {
	PyObject * * const slot = group_excs_str_slot(source);

	return slot != NULL ? *slot : NULL;
}
