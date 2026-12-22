#include "flat_tuple.h"

#include <stdbool.h>

#include "arguments.h"
#include "buffer.h"
#include "getter.h"
#include "owned.h"
#include "result.h"

static PyObject * flat_tuple(PyObject * pieces, PyObject * items);
static bool append_next_pieces(struct buffer * flat, PyObject * pieces, PyObject * iterator);

PyObject * Struct_flat_tuple(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	return (
		refused_argument_count("flat_tuple", 2, count) ? NULL :
		flat_tuple(arguments[0], arguments[1])
	);
}

static PyObject * flat_tuple(PyObject * const pieces, PyObject * const items) {
	PY_OWNED(held_pieces, Py_NewRef(pieces));
	PY_OWNED(iterator, PyObject_GetIter(items));
	BUFFER_OWNED(flat);

	if (iterator == NULL) {
		return NULL;
	}

	while (append_next_pieces(&flat, held_pieces, iterator)) {
	}

	return PyErr_Occurred() == NULL ? buffer_into_tuple(&flat) : NULL;
}

static bool append_next_pieces(
	struct buffer * const flat,
	PyObject * const pieces,
	PyObject * const iterator
) {
	PY_OWNED(item, PyIter_Next(iterator));
	PY_OWNED(next, item != NULL ? read_or_call(pieces, item) : NULL);

	return next != NULL && buffer_extend(flat, next) == RESULT_OK;
}

#ifdef TESTING

#	include "testing.h"

static char const nodes_source[] = {
#	embed "../tests/c/fixtures/flat_tuple/nodes.py" suffix(, '\0')
};

static PyObject * refuse_the_call(
	PyObject * const callable,
	PyObject * const * const arguments,
	size_t const count,
	PyObject * const keyword_names
) {
	PyErr_SetString(PyExc_AssertionError, "the getter was called");

	return NULL;
}

static void test_flat_tuple_reads_the_field_of_a_getter_without_a_call(void) {
	PY_OWNED(fixtures, testing_evaluate(nodes_source));
	PyObject * const children = testing_entry(fixtures, "children");
	PyObject * const nodes = testing_entry(fixtures, "nodes");

	((GetterObject *) children)->vectorcall = refuse_the_call;

	TEST_ASSERT_NULL(PyObject_CallOneArg(children, testing_entry(fixtures, "node")));
	TEST_ASSERT_TRUE(PyErr_ExceptionMatches(PyExc_AssertionError));
	PyErr_Clear();

	PY_OWNED(joined, flat_tuple(children, nodes));

	TEST_ASSERT_NOT_NULL(joined);
	TEST_ASSERT_EQUAL_INT(
		1,
		PyObject_RichCompareBool(joined, testing_entry(fixtures, "joined"), Py_EQ)
	);
}

static void test_a_buffer_moves_to_the_heap_and_keeps_its_references(void) {
	PyObject * const object = PyList_New(0);
	Py_ssize_t const before = Py_REFCNT(object);

	{
		BUFFER_OWNED(buffer);

		for (Py_ssize_t index = 0; index < 3 * BUFFER_INLINE_CAPACITY; index += 1) {
			TEST_ASSERT_EQUAL_INT(RESULT_OK, buffer_append(&buffer, object));
			TEST_ASSERT_EQUAL_INT(index >= BUFFER_INLINE_CAPACITY, buffer.heap != NULL);
		}

		for (Py_ssize_t index = 0; index < 3 * BUFFER_INLINE_CAPACITY; index += 1) {
			TEST_ASSERT_EQUAL_PTR(object, buffer_references(&buffer)[index].object);
		}

		TEST_ASSERT_EQUAL_INT(before + 3 * BUFFER_INLINE_CAPACITY, Py_REFCNT(object));
	}

	TEST_ASSERT_EQUAL_INT(before, Py_REFCNT(object));

	Py_DECREF(object);
}

static void test_a_buffer_refuses_a_size_that_does_not_fit(void) {
	PyObject * const object = PyList_New(0);
	Py_ssize_t const before = Py_REFCNT(object);

	{
		BUFFER_OWNED(buffer);

		TEST_ASSERT_EQUAL_INT(RESULT_OK, buffer_append(&buffer, object));
		TEST_ASSERT_EQUAL_INT(RESULT_ERROR, buffer_reserve(&buffer, PY_SSIZE_T_MAX));
		TEST_ASSERT_TRUE(PyErr_ExceptionMatches(PyExc_MemoryError));
		PyErr_Clear();
		TEST_ASSERT_EQUAL_INT(
			RESULT_ERROR,
			buffer_reserve(&buffer, PY_SSIZE_T_MAX / (Py_ssize_t) sizeof(struct reference))
		);
		TEST_ASSERT_TRUE(PyErr_ExceptionMatches(PyExc_MemoryError));
		PyErr_Clear();
		TEST_ASSERT_EQUAL_INT(1, buffer.size);
		TEST_ASSERT_EQUAL_PTR(object, buffer_references(&buffer)[0].object);
	}

	TEST_ASSERT_EQUAL_INT(before, Py_REFCNT(object));

	Py_DECREF(object);
}

void flat_tuple_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_flat_tuple_reads_the_field_of_a_getter_without_a_call);
	RUN_TEST(test_a_buffer_moves_to_the_heap_and_keeps_its_references);
	RUN_TEST(test_a_buffer_refuses_a_size_that_does_not_fit);
}

#endif
