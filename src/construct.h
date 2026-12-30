#pragma once

#include <Python.h>
#include <stdbool.h>

#include "result.h"

PyObject * Struct_vectorcall(
	PyObject * struct_class,
	PyObject * const * arguments,
	size_t argument_count_and_flags,
	PyObject * keyword_names
);

PyObject * Struct_call(PyObject * struct_class, PyObject * arguments, PyObject * keywords);

int Struct_init_wrapper(PyObject * self, PyObject * arguments, PyObject * keywords);

PyObject * Struct_replace(
	PyObject * self,
	PyObject * const * arguments,
	Py_ssize_t nargs,
	PyObject * keyword_names
);

PyObject * Struct_replace_function(
	PyObject * module,
	PyObject * const * arguments,
	Py_ssize_t count,
	PyObject * keyword_names
);

PyObject * Struct_set_field(PyObject * module, PyObject * arguments);

PyObject * Struct_from_mapping(
	PyObject * module,
	PyObject * const * arguments,
	Py_ssize_t count,
	PyObject * keyword_names
);

struct salix_state;

enum result replace_cache_fill(struct salix_state * state);

struct copy_request {
	struct salix_state * state;
	bool mirrors_deepcopy;
};

PyObject * struct_default_copy(struct copy_request request, PyObject * declared);
