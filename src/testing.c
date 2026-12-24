#ifdef TESTING

#	include <Python.h>
#	include <unity.h>

#	include "owned.h"
#	include "testing.h"

static void test_a_moved_reference_leaves_nothing_behind(void) {
	PyObject * const value = PyList_New(0);
	Py_ssize_t const before = Py_REFCNT(value);
	PyObject * source = value;
	PyObject * const moved = py_move(&source);

	TEST_ASSERT_EQUAL_PTR(value, moved);
	TEST_ASSERT_NULL(source);
	TEST_ASSERT_EQUAL_INT(before, Py_REFCNT(value));

	Py_DECREF(moved);
}

static void test_a_scope_releases_what_it_owns(void) {
	PyObject * const value = PyList_New(0);
	Py_ssize_t const before = Py_REFCNT(value);

	{
		PY_OWNED(owned, Py_NewRef(value));

		TEST_ASSERT_EQUAL_INT(before + 1, Py_REFCNT(owned));
	}

	TEST_ASSERT_EQUAL_INT(before, Py_REFCNT(value));

	Py_DECREF(value);
}

static void test_a_scope_releases_nothing_after_a_move(void) {
	PyObject * const value = PyList_New(0);
	Py_ssize_t const before = Py_REFCNT(value);
	PyObject * escaped = NULL;

	{
		PY_MOVABLE(movable, Py_NewRef(value));

		escaped = py_move(&movable);
	}

	TEST_ASSERT_EQUAL_INT(before + 1, Py_REFCNT(value));

	Py_DECREF(escaped);
	Py_DECREF(value);
}

static void assert_a_scope_releases_references(Py_ssize_t const count) {
	PyObject * const value = PyList_New(0);
	Py_ssize_t const before = Py_REFCNT(value);

	{
		PyObject * on_the_stack[REFERENCES_KEPT_ON_THE_STACK];
		PyObject * * const items = references_allocate(count, on_the_stack);

		TEST_ASSERT_NOT_NULL(items);

		for (Py_ssize_t i = 0; i < count; i += 1) {
			items[i] = Py_NewRef(value);
		}

		PY_OWNED_REFERENCES(owned, ((struct owned_references){.items = items, .count = count}));

		TEST_ASSERT_EQUAL_INT(before + count, Py_REFCNT(value));
		TEST_ASSERT_EQUAL_INT(count <= REFERENCES_KEPT_ON_THE_STACK, owned.items == on_the_stack);
	}

	TEST_ASSERT_EQUAL_INT(before, Py_REFCNT(value));

	Py_DECREF(value);
}

static void test_a_scope_releases_the_references_it_keeps_on_the_stack(void) {
	assert_a_scope_releases_references(REFERENCES_KEPT_ON_THE_STACK);
}

static void test_a_scope_releases_the_references_it_keeps_on_the_heap(void) {
	assert_a_scope_releases_references(REFERENCES_KEPT_ON_THE_STACK + 1);
}

static void test_a_scope_releases_the_references_around_a_null(void) {
	PyObject * const value = PyList_New(0);
	Py_ssize_t const before = Py_REFCNT(value);

	{
		PyObject * items[REFERENCES_KEPT_ON_THE_STACK] = {
			Py_NewRef(value),
			NULL,
			Py_NewRef(value),
		};
		PY_OWNED_REFERENCES(
			owned,
			((struct owned_references){.items = items, .count = REFERENCES_KEPT_ON_THE_STACK})
		);

		TEST_ASSERT_EQUAL_INT(before + 2, Py_REFCNT(value));
		TEST_ASSERT_NULL(owned.items[1]);
	}

	TEST_ASSERT_EQUAL_INT(before, Py_REFCNT(value));

	Py_DECREF(value);
}

static void test_a_place_keeps_the_first_value_published_until_it_is_unpublished(void) {
	PyObject * const first = PyList_New(0);
	PyObject * const second = PyList_New(0);
	Py_ssize_t const before = Py_REFCNT(first);
	_Atomic (PyObject *) place = NULL;

	TEST_ASSERT_NULL(published(&place));
	TEST_ASSERT_TRUE(publish_if_first(&place, first));
	TEST_ASSERT_FALSE(publish_if_first(&place, second));
	TEST_ASSERT_EQUAL_PTR(first, published(&place));
	TEST_ASSERT_EQUAL_INT(before + 1, Py_REFCNT(first));
	TEST_ASSERT_EQUAL_INT(before, Py_REFCNT(second));

	unpublish(&place);

	TEST_ASSERT_NULL(published(&place));
	TEST_ASSERT_EQUAL_INT(before, Py_REFCNT(first));

	Py_DECREF(second);
	Py_DECREF(first);
}

void owned_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_a_moved_reference_leaves_nothing_behind);
	RUN_TEST(test_a_scope_releases_what_it_owns);
	RUN_TEST(test_a_scope_releases_nothing_after_a_move);
	RUN_TEST(test_a_scope_releases_the_references_it_keeps_on_the_stack);
	RUN_TEST(test_a_scope_releases_the_references_it_keeps_on_the_heap);
	RUN_TEST(test_a_scope_releases_the_references_around_a_null);
	RUN_TEST(test_a_place_keeps_the_first_value_published_until_it_is_unpublished);
}

PyObject * testing_evaluate(char const * const source) {
	PyObject * const globals = PyDict_New();

	if (globals == NULL) {
		TEST_FAIL_MESSAGE("could not allocate a namespace");
	}

	PyObject * const prelude = PyRun_String(
		"import salix\nfrom salix import Struct\n",
		Py_file_input,
		globals,
		globals
	);

	if (prelude == NULL) {
		PyErr_Print();
		TEST_FAIL_MESSAGE("could not import salix");
	}

	Py_DECREF(prelude);

	PyObject * const body = PyRun_String(source, Py_file_input, globals, globals);

	if (body == NULL) {
		PyErr_Print();
		TEST_FAIL_MESSAGE(source);
	}

	Py_DECREF(body);

	PyObject * const result = PyDict_GetItemString(globals, "result");

	if (result == NULL) {
		TEST_FAIL_MESSAGE("the source bound no `result`");
	}

	Py_INCREF(result);
	Py_DECREF(globals);

	return result;
}

PyObject * testing_entry(PyObject * const fixtures, char const * const name) {
	PyObject * const entry = PyDict_GetItemString(fixtures, name);

	if (entry == NULL) {
		TEST_FAIL_MESSAGE(name);
	}

	return entry;
}

PyObject * testing_fixture(char const * const source, char const * const name) {
	PY_OWNED(fixtures, testing_evaluate(source));

	return Py_NewRef(testing_entry(fixtures, name));
}

PyObject * testing_refuse_the_call(
	PyObject * const callable,
	PyObject * const * const arguments,
	size_t const count,
	PyObject * const keyword_names
) {
	PyErr_SetString(PyExc_AssertionError, "the getter was called");

	return NULL;
}

static char const instances_source[] = {
#	embed "../tests/c/fixtures/testing/instances.py" suffix(, '\0')
};

PyObject * testing_two_field_instance(void) {
	return testing_fixture(instances_source, "two_field");
}

PyObject * testing_frozen_empty_instance(void) {
	return testing_fixture(instances_source, "frozen_empty");
}

#endif
