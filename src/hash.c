#include <Python.h>

#include "hash.h"
#include "owned.h"
#include "types.h"

enum : Py_hash_t {
	HASH_ERR = -1,
};

Py_hash_t Struct_hash(PyObject * const self) {
	if (!is_struct(self)) {
		PyErr_Format(PyExc_TypeError, "unhashable type: '%.200s'", Py_TYPE(self)->tp_name);

		return HASH_ERR;
	}

	StructType const * const type = struct_type_of(self);
	PY_OWNED(values, PyTuple_New(type->struct_field_count));

	if (values == NULL) {
		return HASH_ERR;
	}

	struct_slots_ref_into(type, self, &PyTuple_GET_ITEM(values, 0), Py_None);

	if (Py_EnterRecursiveCall(" while hashing a struct") != 0) {
		return HASH_ERR;
	}

	Py_hash_t const hash = PyObject_Hash(values);

	Py_LeaveRecursiveCall();

	return hash;
}
