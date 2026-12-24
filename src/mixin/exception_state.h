#pragma once

#include "../result.h"
#include "../types.h"

PyObject * exception_struct_copy(
	StructType * type,
	PyObject * self,
	PyObject * deepcopier,
	PyObject * memo
);
enum result carry_exception_state(
	StructType * type,
	PyObject * copy,
	PyObject * original,
	PyObject * deepcopier,
	PyObject * memo
);
bool has_an_extension_base(PyTypeObject const * cls);
