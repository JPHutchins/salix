#include <Python.h>

#include "deepcopy.h"
#include "../exception_state.h"
#include "../hidden_instance.h"
#include "../../construct/construct.h"
#include "../../owned.h"
#include "../../result.h"
#include "../../types.h"

static PyObject * memo_failure(PyObject * const memo, PyObject * const key) {
	PyObject * error_type = NULL, *error_value = NULL, *traceback = NULL;

	PyErr_Fetch(&error_type, &error_value, &traceback);

	if (PyDict_DelItem(memo, key) < 0) {
		PyErr_Clear();
	}

	PyErr_Restore(error_type, error_value, traceback);

	return NULL;
}

PyObject * Struct_deepcopy(PyObject * const self, PyObject * const memo) {
	if (!PyDict_Check(memo)) {
		PyErr_SetString(PyExc_TypeError, "__deepcopy__() argument must be a dict");

		return NULL;
	}

	PY_OWNED(key, PyLong_FromVoidPtr(self));

	if (key == NULL) {
		return NULL;
	}

	PY_MOVABLE(seeded, memo_entry(memo, key));

	if (seeded == NULL && PyErr_Occurred()) {
		return NULL;
	}

	if (seeded != NULL) {
		return py_move(&seeded);
	}

	HIDDEN_INSTANCE(hidden, hidden_instance_of(Py_TYPE(self)));
	PY_OWNED(held_class, hidden == NULL ? Py_NewRef((PyObject *) Py_TYPE(self)) : NULL);

	if (!is_struct(self)) {
		PY_MOVABLE(
			delegated,
			copy_delegate(self, memo, memo, COPY_DEEP_HOOK_NAME, "un(deep)copyable", true)
		);

		if (delegated == NULL || (delegated != self && PyDict_SetItem(memo, key, delegated) < 0)) {
			return NULL;
		}

		return py_move(&delegated);
	}

	StructType * const type = struct_type_of(self);
	PyTypeObject * const cls = &type->heap_type.ht_type;

	if (type->struct_cannot_create) {
		PyErr_Format(PyExc_TypeError, "cannot create '%.100s' instances", cls->tp_name);

		return NULL;
	}

	PY_MOVABLE(imported, NULL);
	PY_MOVABLE(copier, NULL);
	PY_MOVABLE(
		deferred,
		copy_dispatch_prologue(self, COPY_DEEP_HOOK_NAME, memo, true, &imported, &copier)
	);

	if (deferred != NULL) {
		if (deferred != self && PyDict_SetItem(memo, key, deferred) < 0) {
			return NULL;
		}

		return py_move(&deferred);
	}

	if (PyErr_Occurred()) {
		return NULL;
	}

	PY_MOVABLE(
		reduced,
		copier != NULL || type->struct_copies_through_reduce ? copy_reduction(self, copier) : NULL
	);

	if (reduced == NULL && PyErr_Occurred()) {
		return NULL;
	}

	if (reduced != NULL) {
		PY_MOVABLE(
			reconstructed,
			copy_reconstruct(
				self,
				reduced,
				imported != NULL ? imported : borrowed_copy_module(type->struct_state),
				memo
			)
		);

		if (
			reconstructed == NULL ||
			(reconstructed != self && PyDict_SetItem(memo, key, reconstructed) < 0)
		) {
			return NULL;
		}

		return py_move(&reconstructed);
	}

	if (refused_until_created(type, "deepcopy")) {
		return NULL;
	}

	PY_MOVABLE(short_circuit, interned_copy(type));

	if (short_circuit != NULL) {
		return py_move(&short_circuit);
	}

	PyObject * const known = borrowed_while_copy_is_unchanged(
		type->struct_state,
		&type->struct_state->copy_deepcopy
	);
	PY_OWNED(
		looked_up,
		known == NULL ? PyObject_GetAttr(
			imported != NULL ? imported : borrowed_copy_module(type->struct_state),
			type->struct_state->copy_cache[COPY_DEEPCOPY_NAME]
		) :
		NULL
	);
	PyObject * const deepcopy = known != NULL ? known : looked_up;

	if (deepcopy == NULL) {
		return memo_failure(memo, key);
	}

	PyObject * const tables = borrowed_deepcopy_tables(type->struct_state, deepcopy);

	if (tables == NULL) {
		return memo_failure(memo, key);
	}

	PyObject * const mirrored = (
		PyDict_CheckExact(
			memo
		) && PyTuple_GET_ITEM(tables, DEEPCOPY_FUNCTION) == deepcopy ? tables :
		NULL
	);

	PY_MOVABLE(copy, (
		is_exception_struct(cls) ? exception_struct_copy(type, self, deepcopy, memo) :
		cls->tp_alloc(cls, 0)
	));

	if (copy == NULL) {
		return NULL;
	}

	if (PyDict_SetItem(memo, key, copy) < 0) {
		return NULL;
	}

	PY_MOVABLE(dict, NULL);
	struct_slots_copy_into(type, self, copy, &dict);

	for (Py_ssize_t i = 0; i < type->struct_field_count; i += 1) {
		PyObject * const value = *struct_slot(type, copy, i);

		if (value != NULL) {
			PY_MOVABLE(deep, deep_value(deepcopy, mirrored, memo, value));

			if (deep == NULL) {
				return memo_failure(memo, key);
			}

			Py_XSETREF(*struct_slot(type, copy, i), py_move(&deep));
		}
	}

	for (Py_ssize_t i = 0; i < type->struct_member_count; i += 1) {
		Py_ssize_t const offset = type->struct_member_offsets[i];
		PyObject * const value = *(PyObject * *) ((char *) copy + offset);

		if (value != NULL) {
			PY_MOVABLE(deep, deep_value(deepcopy, mirrored, memo, value));

			if (deep == NULL) {
				return memo_failure(memo, key);
			}

			Py_XSETREF(*((PyObject * *) ((char *) copy + offset)), py_move(&deep));
		}
	}

	if (dict != NULL) {
		PY_OWNED(snapshot, dict_copy(dict));

		if (snapshot == NULL) {
			return memo_failure(memo, key);
		}

		PY_MOVABLE(deep_dict, PyObject_CallFunctionObjArgs(deepcopy, snapshot, memo, NULL));

		if (deep_dict == NULL) {
			return memo_failure(memo, key);
		}

		if (PyObject_GenericSetDict(copy, deep_dict, NULL) < 0) {
			return memo_failure(memo, key);
		}
	}

	if (carry_exception_state(type, copy, self, deepcopy, memo) != RESULT_OK) {
		return memo_failure(memo, key);
	}

#if PY_VERSION_HEX >= 0x030B0000
	if (type->struct_group_family) {
		PyBaseExceptionGroupObject * const source_group = (PyBaseExceptionGroupObject *) self;

		if (
			carry_group_members(
				type,
				copy,
				source_group->msg,
				source_group->excs,
				self,
				deepcopy,
				memo
			) != RESULT_OK
		) {
			return memo_failure(memo, key);
		}
	}
#endif

	return py_move(&copy);
}

#ifdef TESTING

#	include "../../testing.h"

static void test_a_deepcopy_is_equal_and_distinct(void) {
	PyObject * const source = testing_two_field_instance();
	PyObject * const memo = PyDict_New();
	PyObject * const copy = Struct_deepcopy(source, memo);

	TEST_ASSERT_NOT_NULL(memo);
	TEST_ASSERT_NOT_NULL(copy);
	TEST_ASSERT_NOT_EQUAL(source, copy);
	TEST_ASSERT_EQUAL_INT(1, PyObject_RichCompareBool(copy, source, Py_EQ));

	Py_DECREF(copy);
	Py_DECREF(memo);
	Py_DECREF(source);
}

static void test_a_seeded_memo_answers_for_deepcopy(void) {
	PyObject * const source = testing_two_field_instance();
	PyObject * const memo = PyDict_New();
	PyObject * const key = PyLong_FromVoidPtr(source);
	PyObject * const sentinel = PyList_New(0);

	TEST_ASSERT_NOT_NULL(memo);
	TEST_ASSERT_NOT_NULL(key);
	TEST_ASSERT_NOT_NULL(sentinel);
	TEST_ASSERT_EQUAL_INT(0, PyDict_SetItem(memo, key, sentinel));
	TEST_ASSERT_EQUAL_PTR(sentinel, Struct_deepcopy(source, memo));

	Py_DECREF(sentinel);
	Py_DECREF(key);
	Py_DECREF(memo);
	Py_DECREF(source);
}

static void test_a_failed_memo_restore_keeps_the_error_and_the_contract(void) {
	PyObject * const memo = PyDict_New();
	PyObject * const key = PyLong_FromVoidPtr(memo);
	PyObject * const value = PyList_New(0);

	TEST_ASSERT_NOT_NULL(memo);
	TEST_ASSERT_NOT_NULL(key);
	TEST_ASSERT_NOT_NULL(value);
	TEST_ASSERT_EQUAL_INT(0, PyDict_SetItem(memo, key, value));

	PyErr_SetString(PyExc_ValueError, "kept");

	TEST_ASSERT_NULL(memo_failure(memo, key));
	TEST_ASSERT_TRUE(PyErr_ExceptionMatches(PyExc_ValueError));
	TEST_ASSERT_EQUAL_INT(0, PyDict_Contains(memo, key));
	PyErr_Clear();

	Py_DECREF(value);
	Py_DECREF(key);
	Py_DECREF(memo);
}

static void test_the_stdlib_deepcopy_is_mirrored(void) {
	PyObject * const source = testing_two_field_instance();
	PyObject * const memo = PyDict_New();
	PyObject * const copy = Struct_deepcopy(source, memo);
	PyObject * const copy_module = PyImport_ImportModule("copy");
	PyObject * const deepcopy = PyObject_GetAttrString(copy_module, "deepcopy");
	PyObject * const tables = struct_type_of(source)->struct_state->deepcopy_tables;

	TEST_ASSERT_NOT_NULL(copy);
	TEST_ASSERT_NOT_NULL(deepcopy);
	TEST_ASSERT_NOT_NULL(tables);
	TEST_ASSERT_EQUAL_PTR(deepcopy, PyTuple_GET_ITEM(tables, DEEPCOPY_FUNCTION));

	Py_DECREF(deepcopy);
	Py_DECREF(copy_module);
	Py_DECREF(copy);
	Py_DECREF(memo);
	Py_DECREF(source);
}

void deepcopy_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_a_deepcopy_is_equal_and_distinct);
	RUN_TEST(test_a_seeded_memo_answers_for_deepcopy);
	RUN_TEST(test_a_failed_memo_restore_keeps_the_error_and_the_contract);
	RUN_TEST(test_the_stdlib_deepcopy_is_mirrored);
}

#endif
