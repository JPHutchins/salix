#include "reachable.h"

#include <stdbool.h>

#include "arguments.h"
#include "buffer.h"
#include "getter.h"
#include "owned.h"
#include "result.h"

static PyObject * reachable(PyObject * successors, PyObject * roots);
static bool add_next_successors(PyObject * seen, struct buffer * waiting, PyObject * successors);
static enum result add_all(PyObject * seen, struct buffer * waiting, PyObject * iterable);
static enum result add_tuple(PyObject * seen, struct buffer * waiting, PyObject * tuple);
static bool add_next(PyObject * seen, struct buffer * waiting, PyObject * iterator);
static enum result add_if_new(PyObject * seen, struct buffer * waiting, PyObject * item);

PyObject * Struct_reachable(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	return (
		refused_argument_count("reachable", 2, count) ? NULL :
		reachable(arguments[0], arguments[1])
	);
}

static PyObject * reachable(PyObject * const successors, PyObject * const roots) {
	PY_OWNED(held_successors, Py_NewRef(successors));
	PY_OWNED(held_roots, Py_NewRef(roots));
	PY_OWNED(seen, PySet_New(NULL));
	BUFFER_OWNED(waiting);

	if (seen == NULL || add_all(seen, &waiting, held_roots) != RESULT_OK) {
		return NULL;
	}

	while (waiting.size > 0 && add_next_successors(seen, &waiting, held_successors)) {
	}

	return PyErr_Occurred() == NULL ? PyFrozenSet_New(seen) : NULL;
}

static bool add_next_successors(
	PyObject * const seen,
	struct buffer * const waiting,
	PyObject * const successors
) {
	PY_OWNED(item, buffer_take_last(waiting));
	PY_OWNED(found, read_or_call(successors, item));

	return found != NULL && add_all(seen, waiting, found) == RESULT_OK;
}

static enum result add_all(
	PyObject * const seen,
	struct buffer * const waiting,
	PyObject * const iterable
) {
	if (PyTuple_CheckExact(iterable)) {
		return add_tuple(seen, waiting, iterable);
	}

	PY_OWNED(iterator, PyObject_GetIter(iterable));

	if (iterator == NULL) {
		return RESULT_ERROR;
	}

	while (add_next(seen, waiting, iterator)) {
	}

	return PyErr_Occurred() == NULL ? RESULT_OK : RESULT_ERROR;
}

static enum result add_tuple(
	PyObject * const seen,
	struct buffer * const waiting,
	PyObject * const tuple
) {
	for (Py_ssize_t index = 0; index < PyTuple_GET_SIZE(tuple); index += 1) {
		if (add_if_new(seen, waiting, PyTuple_GET_ITEM(tuple, index)) != RESULT_OK) {
			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

static bool add_next(
	PyObject * const seen,
	struct buffer * const waiting,
	PyObject * const iterator
) {
	PY_OWNED(item, PyIter_Next(iterator));

	return item != NULL && add_if_new(seen, waiting, item) == RESULT_OK;
}

static enum result add_if_new(
	PyObject * const seen,
	struct buffer * const waiting,
	PyObject * const item
) {
	Py_ssize_t const size_before = PySet_GET_SIZE(seen);

	return (
		PySet_Add(seen, item) < 0 ? RESULT_ERROR :
		PySet_GET_SIZE(seen) > size_before ? buffer_append(waiting, item) :
		RESULT_OK
	);
}

#ifdef TESTING

#	include "testing.h"

static char const nodes_source[] = {
#	embed "../tests/c/fixtures/reachable/nodes.py" suffix(, '\0')
};

static void test_reachable_reads_the_field_of_a_getter_without_a_call(void) {
	PY_OWNED(fixtures, testing_evaluate(nodes_source));
	PyObject * const children = testing_entry(fixtures, "children");

	((GetterObject *) children)->vectorcall = testing_refuse_the_call;

	TEST_ASSERT_NULL(PyObject_CallOneArg(children, testing_entry(fixtures, "root")));
	TEST_ASSERT_TRUE(PyErr_ExceptionMatches(PyExc_AssertionError));
	PyErr_Clear();

	PY_OWNED(reached, reachable(children, testing_entry(fixtures, "roots")));

	TEST_ASSERT_NOT_NULL(reached);
	TEST_ASSERT_EQUAL_INT(
		1,
		PyObject_RichCompareBool(reached, testing_entry(fixtures, "reached"), Py_EQ)
	);
}

void reachable_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_reachable_reads_the_field_of_a_getter_without_a_call);
}

#endif
