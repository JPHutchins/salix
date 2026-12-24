#include <Python.h>
#include <string.h>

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
static PyObject * * object_member(PyObject * self, PyMemberDef const * member);
static PyObject * object_member_ref(PyObject * self, PyMemberDef const * member);

PyObject * exception_struct_copy(
	StructType * const type,
	PyObject * const self,
	PyObject * const deepcopier,
	PyObject * const memo
) {
	PY_MOVABLE(copy, (
		(
			type->struct_family_owned && has_an_extension_base(&type->heap_type.ht_type)
		) ? family_rebuilt_copy(type, self, deepcopier, memo) :
		allocated_struct_copy(type)
	));

	return (
		(
			copy == NULL ||
			(memo != NULL && carry_exception_state(type, copy, self, NULL, NULL) != RESULT_OK)
		) ? NULL :
		py_move(&copy)
	);
}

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
		for (
			PyMemberDef const * member = (
				(owner->tp_flags & Py_TPFLAGS_HEAPTYPE) == 0 ? owner->tp_members :
				NULL
			);
			member != NULL && member->name != NULL;
			member += 1
		) {
			if (carry_member(member, copy, original, memo) != RESULT_OK) {
				return RESULT_ERROR;
			}
		}
	}

	if (PyErr_GivenExceptionMatches(copy, PyExc_OSError)) {
		((PyOSErrorObject *) copy)->written = ((PyOSErrorObject *) original)->written;
	}

	return RESULT_OK;
}

bool has_an_extension_base(PyTypeObject const * const cls) {
	for (PyTypeObject const * owner = cls; owner != NULL; owner = owner->tp_base) {
		if (strchr(owner->tp_name, '.') != NULL) {
			return true;
		}
	}

	return false;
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
		*(Py_ssize_t *) ((char *) copy + member->offset) = *(Py_ssize_t *) (
			(char *) original +
			member->offset
		);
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

static PyObject * * object_member(PyObject * const self, PyMemberDef const * const member) {
	return (PyObject * *) ((char *) self + member->offset);
}

static PyObject * object_member_ref(PyObject * const self, PyMemberDef const * const member) {
	PyObject * value;

	STRUCT_BEGIN_CRITICAL_SECTION(self);
	value = Py_XNewRef(*object_member(self, member));
	STRUCT_END_CRITICAL_SECTION();

	return value;
}

#ifdef TESTING

#	include "../testing.h"

struct hidden_storage {
	PyException_HEAD
	int hidden_count;
};

static int hidden_storage_init(
	PyObject * const self,
	PyObject * const arguments,
	PyObject * const keywords
) {
	((struct hidden_storage *) self)->hidden_count = (int) PyTuple_GET_SIZE(arguments);

	return ((PyTypeObject *) PyExc_Exception)->tp_init(self, arguments, keywords);
}

static PyTypeObject hidden_storage_type = {
	PyVarObject_HEAD_INIT(NULL, 0)
	.tp_name = "testing.HiddenStorage",
	.tp_basicsize = sizeof(struct hidden_storage),
	.tp_flags = Py_TPFLAGS_DEFAULT | Py_TPFLAGS_BASETYPE,
	.tp_init = hidden_storage_init,
};

static char const struct_on_source[] = {
#	embed "../../tests/c/fixtures/mixin/struct_on.py" suffix(, '\0')
};

static void assert_kept_by(PyObject * const copy, PyObject * const source) {
	TEST_ASSERT_NOT_NULL(copy);
	TEST_ASSERT_NOT_EQUAL(source, copy);
	TEST_ASSERT_EQUAL_INT(2, ((struct hidden_storage *) copy)->hidden_count);
}

static void test_a_copy_keeps_what_an_extension_type_hides(void) {
	hidden_storage_type.tp_base = (PyTypeObject *) PyExc_Exception;

	TEST_ASSERT_EQUAL_INT(0, PyType_Ready(&hidden_storage_type));

	PY_OWNED(struct_on, testing_fixture(struct_on_source, "struct_on"));
	PY_OWNED(cls, PyObject_CallOneArg(struct_on, (PyObject *) &hidden_storage_type));
	PY_OWNED(source, cls != NULL ? PyObject_CallFunction(cls, "is", 2, "missing") : NULL);

	TEST_ASSERT_NOT_NULL(source);
	TEST_ASSERT_EQUAL_INT(2, ((struct hidden_storage *) source)->hidden_count);

	PY_OWNED(copy, PyObject_CallMethod(source, "__copy__", NULL));

	assert_kept_by(copy, source);

	PY_OWNED(memo, PyDict_New());
	PY_OWNED(deep_copy, PyObject_CallMethod(source, "__deepcopy__", "O", memo));

	assert_kept_by(deep_copy, source);

	PY_OWNED(replaced, PyObject_CallMethod(source, "__replace__", NULL));

	assert_kept_by(replaced, source);
}

void exception_state_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_a_copy_keeps_what_an_extension_type_hides);
}

#endif
