#pragma once

#include <Python.h>

#include "result.h"

enum result preorder_install(void);
PyObject * Struct_preorder(PyObject * module, PyObject * const * arguments, Py_ssize_t count);
