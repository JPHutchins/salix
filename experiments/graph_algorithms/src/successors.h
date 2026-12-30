#pragma once

#include <Python.h>
#include <stdbool.h>

#include "getter.h"
#include "owned.h"

struct successors {
	PyObject * function;
	bool is_getter;
};

enum { NODES_AHEAD = 12, EDGES_AHEAD = 8, TARGETS_AHEAD = 4 };

enum result successors_install(void);
struct successors successors_from(PyObject * function);

static inline PyObject * successors_of(
	struct successors const * const successors,
	PyObject * const item
) {
	return (
		successors->is_getter ? getter_read((GetterObject const *) successors->function, item) :
		PyObject_CallOneArg(successors->function, item)
	);
}

static inline PyObject * borrowed_edges(
	struct successors const * const successors,
	PyObject * const item
) {
	GetterObject const * const getter = (GetterObject const *) successors->function;

	return (
		PyObject_TypeCheck(
			item,
			getter->owner
		) ? *(PyObject * *) ((char *) item + getter->field->d_member->offset) :
		NULL
	);
}

static inline PyObject * successors_tuple(
	struct successors const * const successors,
	PyObject * const item
) {
	PY_OWNED(found, successors_of(successors, item));

	return (
		found == NULL ? NULL :
		PyTuple_CheckExact(found) ? Py_NewRef(found) :
		unshared_tuple(found)
	);
}
