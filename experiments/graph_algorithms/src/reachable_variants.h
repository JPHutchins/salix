#pragma once

#include <Python.h>

PyObject * reachable_copied(PyObject * module, PyObject * const * arguments, Py_ssize_t count);
PyObject * reachable_filled(PyObject * module, PyObject * const * arguments, Py_ssize_t count);
PyObject * reachable_queued(PyObject * module, PyObject * const * arguments, Py_ssize_t count);
PyObject * reachable_fetched_ahead(
	PyObject * module,
	PyObject * const * arguments,
	Py_ssize_t count
);
PyObject * reachable_numbered(PyObject * module, PyObject * const * arguments, Py_ssize_t count);
