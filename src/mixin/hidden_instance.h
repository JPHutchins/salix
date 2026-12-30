#pragma once

#include <Python.h>
#include <stdbool.h>

#include "../types.h"

#define HIDDEN_INSTANCE(name, initializer) \
	__attribute__((cleanup(release_hidden_instance))) PyObject * name = (initializer)

static inline bool can_hide_an_instance(PyTypeObject * cls);

static inline PyObject * hidden_instance_of(PyTypeObject * const cls) {
	if (!can_hide_an_instance(cls)) {
		return NULL;
	}

	PyObject * const hidden = cls->tp_alloc(cls, 0);

	if (hidden == NULL) {
		PyErr_Clear();
	} else {
		PyObject_GC_UnTrack(hidden);
	}

	return hidden;
}

static inline void release_hidden_instance(PyObject * const * const hidden) {
	PyTypeObject * const cls = *hidden != NULL ? Py_TYPE(*hidden) : NULL;

	if (cls != NULL && cls->tp_finalize != NULL) {
		PyObject_GC_Del(*hidden);
		Py_DECREF(cls);
	} else {
		Py_XDECREF(*hidden);
	}
}

static inline PyObject * no_longer_hidden(PyObject * const instance) {
#if defined(Py_GIL_DISABLED) && PY_VERSION_HEX >= 0x030E0000
	if (PyObject_IS_GC(instance) && !PyObject_GC_IsTracked(instance)) {
		PyObject_GC_Track(instance);
	}
#endif

	return instance;
}

static inline bool can_hide_an_instance(PyTypeObject * const cls) {
#if defined(Py_GIL_DISABLED) && PY_VERSION_HEX >= 0x030E0000
	return (
		is_struct_class((PyObject *) cls) &&
		unusable_reason((StructType *) cls) == NULL &&
		!((StructType *) cls)->struct_cannot_create &&
		!((StructType *) cls)->struct_copies_through_reduce &&
		!is_exception_struct(cls) &&
		PyType_IS_GC(cls) &&
		cls->tp_finalize == NULL
	);
#else
	return false;
#endif
}
