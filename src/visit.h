#pragma once

#include <Python.h>
#include <stdbool.h>

#include "owned.h"
#include "result.h"

typedef enum result(* visitor)(void * context, PyObject * item);

static inline enum result visit_tuple(PyObject * tuple, visitor visit, void * context);
static inline enum result visit_iterable(PyObject * iterable, visitor visit, void * context);
static inline bool visit_next(PyObject * iterator, visitor visit, void * context);

static inline enum result visit_all(
	PyObject * const iterable,
	visitor const visit,
	void * const context
) {
	return (
		PyTuple_CheckExact(iterable) ? visit_tuple(iterable, visit, context) :
		visit_iterable(iterable, visit, context)
	);
}

static inline enum result visit_tuple(
	PyObject * const tuple,
	visitor const visit,
	void * const context
) {
	for (Py_ssize_t index = 0; index < PyTuple_GET_SIZE(tuple); index += 1) {
		if (visit(context, PyTuple_GET_ITEM(tuple, index)) != RESULT_OK) {
			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

static inline enum result visit_iterable(
	PyObject * const iterable,
	visitor const visit,
	void * const context
) {
	PY_OWNED(iterator, PyObject_GetIter(iterable));

	if (iterator == NULL) {
		return RESULT_ERROR;
	}

	while (visit_next(iterator, visit, context)) {
	}

	return PyErr_Occurred() == NULL ? RESULT_OK : RESULT_ERROR;
}

static inline bool visit_next(
	PyObject * const iterator,
	visitor const visit,
	void * const context
) {
	PY_OWNED(item, PyIter_Next(iterator));

	return item != NULL && visit(context, item) == RESULT_OK;
}
