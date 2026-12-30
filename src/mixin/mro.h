#pragma once

#include <Python.h>
#include <stdbool.h>
#include <string.h>

#include "../mixin.h"
#include "../owned.h"

static inline bool mro_can_go_while_it_is_read(void);
static inline PyObject * mro_ref(PyTypeObject * cls);
static inline PyObject * mro_read_under_the_type_lock(PyTypeObject * cls);

static inline bool only_object_follows_the_mixin(PyTypeObject * const cls) {
	PY_OWNED(held_mro, mro_can_go_while_it_is_read() ? mro_ref(cls) : NULL);
	PyObject * const mro = held_mro != NULL ? held_mro : cls->tp_mro;
	Py_ssize_t const count = PyTuple_GET_SIZE(mro);
	Py_ssize_t mixin = 0;

	while (mixin < count && PyTuple_GET_ITEM(mro, mixin) != (PyObject *) &StructMixin_Type) {
		mixin += 1;
	}

	return (
		mixin == count - 2 &&
		PyTuple_GET_ITEM(mro, count - 1) == (PyObject *) &PyBaseObject_Type
	);
}

static inline PyObject * mro_ref(PyTypeObject * const cls) {
	if (PY_VERSION_HEX >= 0x030E0000 && mro_can_go_while_it_is_read()) {
		return mro_read_under_the_type_lock(cls);
	}

	return Py_NewRef(cls->tp_mro);
}

static inline bool mro_can_go_while_it_is_read(void) {
#if !defined(Py_GIL_DISABLED) || PY_VERSION_HEX >= 0x030F0000
	return false;
#elif PY_VERSION_HEX >= 0x030E0000
	return Py_Version < 0x030E04F0;
#else
	return true;
#endif
}

static inline PyObject * mro_read_under_the_type_lock(PyTypeObject * const cls) {
	PyGetSetDef const * attribute = PyType_Type.tp_getset;

	while (strcmp(attribute->name, "__mro__") != 0) {
		attribute += 1;
	}

	return attribute->get((PyObject *) cls, attribute->closure);
}
