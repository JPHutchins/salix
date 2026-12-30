#pragma once

#include <Python.h>

#include "result.h"

enum result snapshot_install(PyObject * module);
PyObject * snapshot(PyObject * module, PyObject * const * arguments, Py_ssize_t count);
PyObject * snapshot_fetched_ahead(
	PyObject * module,
	PyObject * const * arguments,
	Py_ssize_t count
);
PyObject * components_by_numbering(
	PyObject * module,
	PyObject * const * arguments,
	Py_ssize_t count
);
PyObject * dominators_by_numbering(
	PyObject * module,
	PyObject * const * arguments,
	Py_ssize_t count
);
PyObject * topological_by_numbering(
	PyObject * module,
	PyObject * const * arguments,
	Py_ssize_t count
);
PyObject * breadth_first_by_numbering(
	PyObject * module,
	PyObject * const * arguments,
	Py_ssize_t count
);
