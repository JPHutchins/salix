#include <Python.h>

#include "mixin.h"
#include "../construct/construct.h"

bool python_itself_assigns(PyObject * const self, PyObject * const name) {
	return (
		is_exception_struct(Py_TYPE(self)) &&
		(
			PyUnicode_CompareWithASCIIString(name, "__traceback__") == 0 ||
			PyUnicode_CompareWithASCIIString(name, "__cause__") == 0 ||
			PyUnicode_CompareWithASCIIString(name, "__context__") == 0 ||
			PyUnicode_CompareWithASCIIString(name, "__suppress_context__") == 0 ||
			PyUnicode_CompareWithASCIIString(name, "__notes__") == 0 ||
			(
				PyErr_GivenExceptionMatches(self, PyExc_AttributeError) &&
				(
					PyUnicode_CompareWithASCIIString(name, "name") == 0 ||
					PyUnicode_CompareWithASCIIString(name, "obj") == 0
				)
			)
		) &&
		find_field(struct_type_of(self), name).tag == FIELD_LOOKUP_MISSING
	);
}
