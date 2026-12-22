#pragma once

#include <Python.h>
#include <stdbool.h>

#include "owned.h"

static inline bool is_only_reference(PyObject * object);

static inline PyObject * private_dict_find_or_add(
	PyObject * const dict,
	PyObject * const key,
	PyObject * const value
) {
#if PY_VERSION_HEX >= 0x030D0000
	PyObject * found;

	return PyDict_SetDefaultRef(dict, key, value, &found) < 0 ? NULL : found;
#else
	return Py_XNewRef(PyDict_SetDefault(dict, key, value));
#endif
}

static inline PyObject * private_dict_publish(PyObject * * const dict) {
	return is_only_reference(*dict) ? py_move(dict) : PyDict_Copy(*dict);
}

static inline bool is_only_reference(PyObject * const object) {
#if PY_VERSION_HEX >= 0x030E0000
	return PyUnstable_Object_IsUniquelyReferenced(object);
#elif defined(Py_GIL_DISABLED)
	return false;
#else
	return Py_REFCNT(object) == 1;
#endif
}
