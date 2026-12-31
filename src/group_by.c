#include "group_by.h"

#include "arguments.h"
#include "buffer.h"
#include "getter.h"
#include "owned.h"
#include "private_dict.h"
#include "result.h"
#include "visit.h"

struct grouping {
	PyObject * key;
	PyObject * lists;
	PyObject * * unused_list;
	struct buffer * keys_and_lists;
};

static PyObject * group_by(PyObject * key, PyObject * items);
static PyObject * group_all(PyObject * key, PyObject * items);
static enum result append_to_group(void * grouping, PyObject * item);
static PyObject * find_or_add_list(struct grouping const * grouping, PyObject * key);
static PyObject * tuples_by_key(struct buffer * keys_and_lists);

PyObject * Struct_group_by(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	return (
		refused_argument_count("group_by", 2, count) ? NULL :
		group_by(arguments[0], arguments[1])
	);
}

static PyObject * group_by(PyObject * const key, PyObject * const items) {
	PY_MOVABLE(tuples, group_all(key, items));

	return tuples != NULL ? private_dict_publish(&tuples) : NULL;
}

static PyObject * group_all(PyObject * const key, PyObject * const items) {
	PY_OWNED(held_key, function_ref_for_query(key));
	PY_OWNED(held_items, Py_NewRef(items));
	PY_OWNED(lists, PyDict_New());
	PY_MOVABLE(unused_list, NULL);
	BUFFER_OWNED(keys_and_lists);
	struct grouping grouping = {
		.key = held_key,
		.lists = lists,
		.unused_list = &unused_list,
		.keys_and_lists = &keys_and_lists,
	};

	return (
		lists == NULL || visit_all(held_items, append_to_group, &grouping) != RESULT_OK ? NULL :
		tuples_by_key(&keys_and_lists)
	);
}

static enum result append_to_group(void * const context, PyObject * const item) {
	struct grouping const * const grouping = context;
	PY_OWNED(key, read_or_call(grouping->key, item));
	PY_OWNED(list, key != NULL ? find_or_add_list(grouping, key) : NULL);

	return list != NULL && PyList_Append(list, item) == 0 ? RESULT_OK : RESULT_ERROR;
}

static PyObject * find_or_add_list(struct grouping const * const grouping, PyObject * const key) {
	if (*grouping->unused_list == NULL) {
		*grouping->unused_list = PyList_New(0);
	}

	PY_MOVABLE(
		list,
		*grouping->unused_list == NULL ? NULL :
		private_dict_find_or_add(grouping->lists, key, * grouping->unused_list)
	);

	if (list == NULL || list != *grouping->unused_list) {
		return py_move(&list);
	}

	Py_CLEAR(*grouping->unused_list);

	return (
		buffer_append(
			grouping->keys_and_lists,
			key
		) == RESULT_OK && buffer_append(
			grouping->keys_and_lists,
			list
		) == RESULT_OK ? py_move(&list) :
		NULL
	);
}

static PyObject * tuples_by_key(struct buffer * const keys_and_lists) {
	PY_MOVABLE(tuples, PyDict_New());

	if (tuples == NULL) {
		return NULL;
	}

	for (Py_ssize_t index = 0; index < keys_and_lists->size; index += 2) {
		PY_OWNED(tuple, PyList_AsTuple(buffer_references(keys_and_lists)[index + 1].object));

		if (
			tuple == NULL ||
			PyDict_SetItem(tuples, buffer_references(keys_and_lists)[index].object, tuple) < 0
		) {
			return NULL;
		}
	}

	if (keys_and_lists->size > 2 * PyDict_GET_SIZE(tuples)) {
		PyErr_SetString(PyExc_RuntimeError, "a key changed while the items were grouped");

		return NULL;
	}

	return py_move(&tuples);
}

#ifdef TESTING

#	include "testing.h"

static char const items_source[] = {
#	embed "../tests/c/fixtures/group_by/items.py" suffix(, '\0')
};

static void test_group_by_reads_the_field_of_a_getter_without_a_call(void) {
	PY_OWNED(fixtures, testing_evaluate(items_source));
	PyObject * const key = testing_entry(fixtures, "key");

	((GetterObject *) key)->vectorcall = testing_refuse_the_call;

	TEST_ASSERT_NULL(PyObject_CallOneArg(key, testing_entry(fixtures, "item")));
	TEST_ASSERT_TRUE(PyErr_ExceptionMatches(PyExc_AssertionError));
	PyErr_Clear();

	PY_OWNED(found, group_by(key, testing_entry(fixtures, "items")));

	TEST_ASSERT_NOT_NULL(found);
	TEST_ASSERT_EQUAL_INT(
		1,
		PyObject_RichCompareBool(found, testing_entry(fixtures, "expected"), Py_EQ)
	);
}

void group_by_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_group_by_reads_the_field_of_a_getter_without_a_call);
}

#endif
