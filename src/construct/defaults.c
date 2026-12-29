#include <Python.h>

#include "construct.h"
#include "../owned.h"
#include "../result.h"
#include "../hash.h"
#include "../types.h"
#include "../mixin/mixin.h"

typedef PyObject * (*default_copier)(struct copy_request request, PyObject * declared);

static PyObject * borrowed_default_deepcopy(struct salix_state * state);

static PyObject * copy_list(PyObject * const declared) {
	return PyList_GetSlice(declared, 0, PyList_GET_SIZE(declared));
}

static PyObject * copy_declared(PyObject * const declared, PyObject * const seed) {
	return PyObject_CallOneArg((PyObject *) Py_TYPE(declared), seed);
}

static PyObject * deep_copy_or_share(struct copy_request const request, PyObject * const declared) {
	PyObject * const deepcopy = borrowed_default_deepcopy(request.state);

	if (deepcopy == NULL) {
		return NULL;
	}

	PY_MOVABLE(
		mirrored,
		request.mirrors_deepcopy ? fresh_deepcopy(request.state, deepcopy, declared) : NULL
	);
	PY_MOVABLE(
		deep_copied,
		mirrored != NULL || PyErr_Occurred() ? py_move(&mirrored) :
		PyObject_CallOneArg(deepcopy, declared)
	);

	if (deep_copied != NULL) {
		return py_move(&deep_copied);
	}

	if (!PyErr_ExceptionMatches(PyExc_TypeError)) {
		return NULL;
	}

	PyErr_Clear();

	return Py_NewRef(declared);
}

static PyObject * copy_or_base(
	struct copy_request const request,
	PyObject * const declared,
	PyObject * (* const base_copy) (PyObject *)
) {
	Py_ssize_t const size = PyObject_Size(declared);

	if (size < 0) {
		return NULL;
	}

	if (size > 0) {
		return deep_copy_or_share(request, declared);
	}

	PY_MOVABLE(seed, base_copy(declared));

	if (seed == NULL) {
		return NULL;
	}

	PY_MOVABLE(copied, copy_declared(declared, seed));

	if (copied != NULL && copied != declared) {
		return py_move(&copied);
	}

	if (copied == NULL && !PyErr_ExceptionMatches(PyExc_TypeError)) {
		return NULL;
	}

	PyErr_Clear();

	return base_copy(declared);
}

static PyObject * copy_list_or_base(struct copy_request const request, PyObject * const declared) {
	return copy_or_base(request, declared, copy_list);
}

static PyObject * copy_dict_or_base(struct copy_request const request, PyObject * const declared) {
	return copy_or_base(request, declared, PyDict_Copy);
}

static PyObject * copy_set_or_base(struct copy_request const request, PyObject * const declared) {
	return copy_or_base(request, declared, PySet_New);
}

static PyObject * copy_bytearray_or_base(
	struct copy_request const request,
	PyObject * const declared
) {
	return copy_or_base(request, declared, PyByteArray_FromObject);
}

static default_copier copies_default(PyTypeObject * const kind) {
	if (kind == &PyTuple_Type || kind == &PyFrozenSet_Type) {
		return NULL;
	}

	if (PyType_IsSubtype(kind, &PyList_Type)) {
		return copy_list_or_base;
	}

	if (PyType_IsSubtype(kind, &PyDict_Type)) {
		return copy_dict_or_base;
	}

	if (PyType_IsSubtype(kind, &PySet_Type)) {
		return copy_set_or_base;
	}

	if (PyType_IsSubtype(kind, &PyByteArray_Type)) {
		return copy_bytearray_or_base;
	}

	return NULL;
}

static PyObject * borrowed_default_deepcopy(struct salix_state * const state) {
	if (published(&state->default_deepcopy) == NULL) {
		PY_OWNED(copy_module, PyImport_ImportModule("copy"));
		PY_OWNED(
			deepcopy,
			copy_module != NULL ?
				PyObject_GetAttr(copy_module, state->copy_cache[COPY_DEEPCOPY_NAME]) :
			NULL
		);

		if (deepcopy == NULL) {
			return NULL;
		}

		publish_if_first(&state->default_deepcopy, deepcopy);
	}

	return published(&state->default_deepcopy);
}

enum default_probe { DEFAULT_PROBE_SHARE, DEFAULT_PROBE_DEEPCOPY, DEFAULT_PROBE_ERROR };

enum probe_prediction { PROBE_PREDICTED_SHARE, PROBE_PREDICTED_DEEPCOPY, PROBE_UNPREDICTED };

static bool hashes_without_user_code(PyTypeObject * const kind) {
	return (
		kind == Py_TYPE(Py_None) ||
		kind == &PyBool_Type ||
		kind == &PyLong_Type ||
		kind == &PyFloat_Type ||
		kind == &PyComplex_Type ||
		kind == &PyUnicode_Type ||
		kind == &PyBytes_Type
	);
}

static bool declines_to_hash(PyTypeObject * const kind) {
	return (
		kind == &PyList_Type ||
		kind == &PyDict_Type ||
		kind == &PySet_Type ||
		kind == &PyByteArray_Type
	);
}

static enum probe_prediction predicted_struct_probe(PyObject * const declared) {
	if (Py_TYPE(declared)->tp_hash != Struct_hash || !is_struct(declared)) {
		return PROBE_UNPREDICTED;
	}

	if (Py_EnterRecursiveCall(" while hashing a struct") != 0) {
		PyErr_Clear();

		return PROBE_PREDICTED_SHARE;
	}

	StructType const * const type = struct_type_of(declared);
	enum probe_prediction predicted = PROBE_PREDICTED_SHARE;

	STRUCT_BEGIN_CRITICAL_SECTION(declared);

	for (
		Py_ssize_t i = 0;
		predicted == PROBE_PREDICTED_SHARE && i < type->struct_field_count;
		i += 1
	) {
		PyObject * const value = *struct_slot(type, declared, i);
		PyTypeObject * const kind = value != NULL ? Py_TYPE(value) : Py_TYPE(Py_None);

		predicted = (
			hashes_without_user_code(kind) ? PROBE_PREDICTED_SHARE :
			declines_to_hash(kind) ? PROBE_PREDICTED_DEEPCOPY :
			PROBE_UNPREDICTED
		);
	}

	STRUCT_END_CRITICAL_SECTION();
	Py_LeaveRecursiveCall();

	return predicted;
}

static enum default_probe probe_default(PyObject * const declared) {
	PyTypeObject * const kind = Py_TYPE(declared);

	if (kind->tp_hash == NULL || kind->tp_hash == PyObject_HashNotImplemented) {
		return DEFAULT_PROBE_SHARE;
	}

	if (PyObject_Hash(declared) != -1 || !PyErr_Occurred()) {
		return DEFAULT_PROBE_SHARE;
	}

	if (PyErr_ExceptionMatches(PyExc_RecursionError)) {
		PyErr_Clear();

		return DEFAULT_PROBE_SHARE;
	}

	if (!PyErr_ExceptionMatches(PyExc_TypeError) && !PyErr_ExceptionMatches(PyExc_ValueError)) {
		return DEFAULT_PROBE_ERROR;
	}

	PyErr_Clear();

	return DEFAULT_PROBE_DEEPCOPY;
}

static bool is_mutable_struct(PyObject * const declared) {
	return is_struct(declared) && !struct_type_of(declared)->struct_options.frozen;
}

static bool is_immutable_throughout(PyObject * const declared) {
	return (
		!PyType_HasFeature(Py_TYPE(declared), Py_TPFLAGS_HEAPTYPE) &&
		(
			hashes_without_user_code(Py_TYPE(declared)) ||
			(PyTuple_CheckExact(declared) && PyTuple_GET_SIZE(declared) == 0)
		)
	);
}

static bool copying_can_run_user_code(PyObject * const declared) {
	bool const is_builtin_container = (
		PyList_CheckExact(declared) ||
		PyDict_CheckExact(declared) ||
		PySet_CheckExact(declared) ||
		PyByteArray_CheckExact(declared)
	);

	return !is_builtin_container || PyObject_Size(declared) > 0;
}

PyObject * struct_default_copy(struct copy_request const request, PyObject * const declared) {
	if (is_immutable_throughout(declared)) {
		return Py_NewRef(declared);
	}

	PY_OWNED(held_default, copying_can_run_user_code(declared) ? Py_NewRef(declared) : NULL);
	default_copier const copy = copies_default(Py_TYPE(declared));

	if (copy != NULL) {
		return copy(request, declared);
	}

	if (is_mutable_struct(declared)) {
		return deep_copy_or_share(request, declared);
	}

	switch (predicted_struct_probe(declared)) {
		case PROBE_PREDICTED_SHARE:
			return Py_NewRef(declared);
		case PROBE_PREDICTED_DEEPCOPY:
			return deep_copy_or_share(request, declared);
		case PROBE_UNPREDICTED:
			break;
	}

	switch (probe_default(declared)) {
		case DEFAULT_PROBE_SHARE:
			return Py_NewRef(declared);
		case DEFAULT_PROBE_DEEPCOPY:
			break;
		case DEFAULT_PROBE_ERROR:
			return NULL;
	}

	return deep_copy_or_share(request, declared);
}

PyObject * Struct_set_field(PyObject * const module, PyObject * const arguments) {
	PyObject * self = NULL;
	PyObject * name = NULL;
	PyObject * value = NULL;

	if (!PyArg_UnpackTuple(arguments, "set_field", 3, 3, &self, &name, &value)) {
		return NULL;
	}

	if (!is_struct(self)) {
		PyErr_Format(
			PyExc_TypeError,
			"set_field() expects a struct, not %.200s",
			Py_TYPE(self)->tp_name
		);

		return NULL;
	}

	if (!PyUnicode_Check(name)) {
		PyErr_Format(
			PyExc_TypeError,
			"set_field() field name must be str, not %.200s",
			Py_TYPE(name)->tp_name
		);

		return NULL;
	}

	StructType * const type = struct_type_of(self);
	struct field_lookup const found = find_field(type, name);

	switch (found.tag) {
		case FIELD_LOOKUP_ERROR:
			return NULL;
		case FIELD_LOOKUP_MISSING:
			PyErr_Format(
				PyExc_AttributeError,
				"%.200s has no field '%U'",
				struct_type_name(type),
				name
			);

			return NULL;
		case FIELD_LOOKUP_FOUND:
			if (write_slot(type, self, found.index, value) != RESULT_OK) {
				return NULL;
			}
	}

	Py_RETURN_NONE;
}
