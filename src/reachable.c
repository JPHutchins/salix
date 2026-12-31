#include "reachable.h"

#include <stdbool.h>

#include "arguments.h"
#include "buffer.h"
#include "getter.h"
#include "owned.h"
#include "result.h"
#include "visit.h"

struct walk {
	PyObject * successors;
	PyObject * seen;
	struct buffer * waiting;
};

static PyObject * reachable(PyObject * successors, PyObject * roots);
static bool add_next_successors(struct walk * walk);
static enum result add_if_new(void * walk, PyObject * item);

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
	PY_OWNED(held_successors, function_ref_for_query(successors));
	PY_OWNED(held_roots, Py_NewRef(roots));
	PY_OWNED(seen, PySet_New(NULL));
	BUFFER_OWNED(waiting);
	struct walk walk = {
		.successors = held_successors,
		.seen = seen,
		.waiting = &waiting,
	};

	if (seen == NULL || visit_all(held_roots, add_if_new, &walk) != RESULT_OK) {
		return NULL;
	}

	while (waiting.size > 0 && add_next_successors(&walk)) {
	}

	return PyErr_Occurred() == NULL ? PyFrozenSet_New(seen) : NULL;
}

static bool add_next_successors(struct walk * const walk) {
	PY_OWNED(item, buffer_take_last(walk->waiting));
	PY_OWNED(found, read_or_call(walk->successors, item));

	return found != NULL && visit_all(found, add_if_new, walk) == RESULT_OK;
}

static enum result add_if_new(void * const context, PyObject * const item) {
	struct walk const * const walk = context;
	Py_ssize_t const size_before = PySet_GET_SIZE(walk->seen);

	return (
		PySet_Add(walk->seen, item) < 0 ? RESULT_ERROR :
		PySet_GET_SIZE(walk->seen) > size_before ? buffer_append(walk->waiting, item) :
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
