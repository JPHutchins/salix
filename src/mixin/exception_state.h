#pragma once

#include "../result.h"
#include "../types.h"

enum result carry_exception_state(
	StructType * type,
	PyObject * copy,
	PyObject * original,
	PyObject * deepcopier,
	PyObject * memo
);
