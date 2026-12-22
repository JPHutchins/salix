#pragma once

#include <Python.h>
#include <stdbool.h>

static inline bool refused_argument_count(
	char const * const function,
	Py_ssize_t const expected,
	Py_ssize_t const given
) {
	if (given == expected) {
		return false;
	}

	PyErr_Format(
		PyExc_TypeError,
		"%s() takes exactly %zd arguments (%zd given)",
		function,
		expected,
		given
	);

	return true;
}
