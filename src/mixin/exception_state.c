#include <Python.h>

#include "exception_state.h"
#include "deepcopy/deepcopy.h"
#include "../construct/construct.h"
#include "../owned.h"

static enum result carry_member(
	PyMemberDef const * member,
	PyObject * copy,
	PyObject * original,
	PyObject * memo
);

enum result carry_exception_state(
	StructType * const type,
	PyObject * const copy,
	PyObject * const original,
	PyObject * const deepcopier,
	PyObject * const memo
) {
	PyTypeObject * const cls = &type->heap_type.ht_type;

	if (!is_exception_struct(cls)) {
		return RESULT_OK;
	}

	if (set_exception_args_from_original(type, copy, original, deepcopier, memo) != RESULT_OK) {
		return RESULT_ERROR;
	}

	for (PyTypeObject const * owner = cls; owner != NULL; owner = owner->tp_base) {
		bool const is_static = (owner->tp_flags & Py_TPFLAGS_HEAPTYPE) == 0;

		for (
			PyMemberDef const * member = is_static ? owner->tp_members : NULL;
			member != NULL && member->name != NULL;
			member += 1
		) {
			if (carry_member(member, copy, original, memo) != RESULT_OK) {
				return RESULT_ERROR;
			}
		}
	}

	if (PyType_IsSubtype(cls, (PyTypeObject *) PyExc_OSError)) {
		((PyOSErrorObject *) copy)->written = ((PyOSErrorObject *) original)->written;
	}

	return RESULT_OK;
}

static PyObject * * object_member(PyObject * const self, PyMemberDef const * const member) {
	return (PyObject * *) ((char *) self + member->offset);
}

static Py_ssize_t * size_member(PyObject * const self, PyMemberDef const * const member) {
	return (Py_ssize_t *) ((char *) self + member->offset);
}

static PyObject * object_member_ref(PyObject * const self, PyMemberDef const * const member) {
	PyObject * value;

	STRUCT_BEGIN_CRITICAL_SECTION(self);
	value = Py_XNewRef(*object_member(self, member));
	STRUCT_END_CRITICAL_SECTION();

	return value;
}

static enum result carry_member(
	PyMemberDef const * const member,
	PyObject * const copy,
	PyObject * const original,
	PyObject * const memo
) {
	if ((member->flags & READ_ONLY_MEMBER) != 0) {
		return RESULT_OK;
	}

	if (member->type == SIZE_MEMBER) {
		*size_member(copy, member) = *size_member(original, member);
	}

	if (member->type != OBJECT_MEMBER) {
		return RESULT_OK;
	}

	PY_MOVABLE(value, object_member_ref(original, member));
	PY_MOVABLE(copied, memo != NULL && value != NULL ? remembered(memo, value) : NULL);

	if (copied == NULL && PyErr_Occurred()) {
		return RESULT_ERROR;
	}

	Py_XSETREF(*object_member(copy, member), py_move(copied != NULL ? &copied : &value));

	return RESULT_OK;
}
