#include "count_by.h"

#include <stdbool.h>

#include "arguments.h"
#include "getter.h"
#include "owned.h"
#include "private_dict.h"
#include "result.h"
#include "types.h"
#include "visit.h"

enum { FIRST_TALLIED_COUNT = 3, FIRST_TALLY_CAPACITY = 8, FIRST_POSITION = -2 };

struct counting {
	PyObject * key;
	PyObject * counts;
	PyObject * one;
	Py_ssize_t * tallies;
	Py_ssize_t size;
	Py_ssize_t capacity;
};

#define COUNTING_OWNED(name, ...) \
	__attribute__((cleanup(counting_release))) struct counting name = {__VA_ARGS__}

static PyObject * count_by(PyObject * key, PyObject * items);
static PyObject * count_all(PyObject * key, PyObject * items);
static enum result count_item(void * counting, PyObject * item);
static enum result count_key(struct counting * counting, PyObject * key);
static enum result count_again(struct counting * counting, PyObject * key, Py_ssize_t found);
static enum result tally(struct counting * counting, PyObject * key);
static enum result reserve_tally(struct counting * counting);
static enum result replace_tallied_counts(struct counting const * counting);
static bool replace_next_tallied_count(struct counting const * counting, Py_ssize_t * cursor);
static enum result set_count(PyObject * counts, PyObject * key, Py_ssize_t count);
static enum result refuse_a_position_that_is_left(struct counting const * counting);
static PyObject * next_tallied_key(
	struct counting const * counting,
	Py_ssize_t * cursor,
	Py_ssize_t * position
);
static Py_ssize_t position_of(struct counting const * counting, PyObject * count);
static bool is_a_position(struct counting const * counting, long long count);
static void counting_release(struct counting * counting);

PyObject * Struct_count_by(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	return (
		refused_argument_count("count_by", 2, count) ? NULL :
		count_by(arguments[0], arguments[1])
	);
}

static PyObject * count_by(PyObject * const key, PyObject * const items) {
	PY_MOVABLE(counts, count_all(key, items));

	return counts != NULL ? private_dict_publish(&counts) : NULL;
}

static PyObject * count_all(PyObject * const key, PyObject * const items) {
	PY_OWNED(held_key, function_ref_for_query(key));
	PY_OWNED(held_items, Py_NewRef(items));
	PY_MOVABLE(counts, PyDict_New());
	PY_OWNED(one, PyLong_FromLong(1));
	COUNTING_OWNED(counting, .key = held_key, .counts = counts, .one = one);

	if (counts == NULL || one == NULL) {
		return NULL;
	}

	return (
		visit_all(
			held_items,
			count_item,
			&counting
		) == RESULT_OK && replace_tallied_counts(&counting) == RESULT_OK ? py_move(&counts) :
		NULL
	);
}

static enum result count_item(void * const context, PyObject * const item) {
	struct counting * const counting = context;
	PY_OWNED(key, read_or_call(counting->key, item));

	return key != NULL ? count_key(counting, key) : RESULT_ERROR;
}

static enum result count_key(struct counting * const counting, PyObject * const key) {
	Py_ssize_t const size_before = PyDict_GET_SIZE(counting->counts);
	PY_OWNED(found, private_dict_find_or_add(counting->counts, key, counting->one));

	return (
		found == NULL ? RESULT_ERROR :
		PyDict_GET_SIZE(counting->counts) > size_before ? RESULT_OK :
		count_again(counting, key, PyLong_AsSsize_t(found))
	);
}

static enum result count_again(
	struct counting * const counting,
	PyObject * const key,
	Py_ssize_t const found
) {
	if (is_a_position(counting, found)) {
		counting->tallies[FIRST_POSITION - found] += 1;

		return RESULT_OK;
	}

	return (
		found == -1 && PyErr_Occurred() != NULL ? RESULT_ERROR :
		found < FIRST_TALLIED_COUNT - 1 ? set_count(counting->counts, key, found + 1) :
		tally(counting, key)
	);
}

static enum result tally(struct counting * const counting, PyObject * const key) {
	if (reserve_tally(counting) != RESULT_OK) {
		return RESULT_ERROR;
	}

	counting->tallies[counting->size] = FIRST_TALLIED_COUNT;
	counting->size += 1;

	return set_count(counting->counts, key, FIRST_POSITION - (counting->size - 1));
}

static enum result reserve_tally(struct counting * const counting) {
	if (counting->size < counting->capacity) {
		return RESULT_OK;
	}

	Py_ssize_t const capacity = Py_MAX(FIRST_TALLY_CAPACITY, 2 * counting->capacity);
	Py_ssize_t * tallies = counting->tallies;
	PyMem_Resize(tallies, Py_ssize_t, capacity);

	if (tallies == NULL) {
		PyErr_NoMemory();

		return RESULT_ERROR;
	}

	counting->tallies = tallies;
	counting->capacity = capacity;

	return RESULT_OK;
}

static enum result replace_tallied_counts(struct counting const * const counting) {
	if (counting->size == 0) {
		return RESULT_OK;
	}

	Py_ssize_t cursor = 0;

	while (replace_next_tallied_count(counting, &cursor)) {
	}

	return PyErr_Occurred() == NULL ? refuse_a_position_that_is_left(counting) : RESULT_ERROR;
}

static bool replace_next_tallied_count(
	struct counting const * const counting,
	Py_ssize_t * const cursor
) {
	Py_ssize_t position = 0;
	PY_OWNED(key, next_tallied_key(counting, cursor, &position));

	return (
		key != NULL &&
		set_count(counting->counts, key, counting->tallies[position]) == RESULT_OK
	);
}

static enum result set_count(
	PyObject * const counts,
	PyObject * const key,
	Py_ssize_t const count
) {
	PY_OWNED(boxed, PyLong_FromSsize_t(count));

	return boxed != NULL && PyDict_SetItem(counts, key, boxed) == 0 ? RESULT_OK : RESULT_ERROR;
}

static enum result refuse_a_position_that_is_left(struct counting const * const counting) {
	Py_ssize_t cursor = 0;
	Py_ssize_t position = 0;
	PY_OWNED(key, next_tallied_key(counting, &cursor, &position));

	if (key == NULL) {
		return RESULT_OK;
	}

	PyErr_SetString(PyExc_RuntimeError, "a key changed while the items were counted");

	return RESULT_ERROR;
}

static PyObject * next_tallied_key(
	struct counting const * const counting,
	Py_ssize_t * const cursor,
	Py_ssize_t * const position
) {
	PyObject * key = NULL;
	PyObject * count = NULL;
	PyObject * found = NULL;

	STRUCT_BEGIN_CRITICAL_SECTION(counting->counts);

	while (found == NULL && PyDict_Next(counting->counts, cursor, &key, &count)) {
		*position = position_of(counting, count);
		found = *position >= 0 ? Py_NewRef(key) : NULL;
	}

	STRUCT_END_CRITICAL_SECTION();

	return found;
}

static Py_ssize_t position_of(struct counting const * const counting, PyObject * const count) {
	int overflow = 0;
	long long const value = (
		PyLong_CheckExact(count) ? PyLong_AsLongLongAndOverflow(count, &overflow) :
		0
	);

	return is_a_position(counting, value) ? (Py_ssize_t) (FIRST_POSITION - value) : -1;
}

static bool is_a_position(struct counting const * const counting, long long const count) {
	return count <= FIRST_POSITION && FIRST_POSITION - count < counting->size;
}

static void counting_release(struct counting * const counting) {
	PyMem_Free(counting->tallies);
}

#ifdef TESTING

#	include "testing.h"

static char const items_source[] = {
#	embed "../tests/c/fixtures/count_by/items.py" suffix(, '\0')
};

static void test_count_by_reads_the_field_of_a_getter_without_a_call(void) {
	PY_OWNED(fixtures, testing_evaluate(items_source));
	PyObject * const key = testing_entry(fixtures, "key");

	((GetterObject *) key)->vectorcall = testing_refuse_the_call;

	TEST_ASSERT_NULL(PyObject_CallOneArg(key, testing_entry(fixtures, "item")));
	TEST_ASSERT_TRUE(PyErr_ExceptionMatches(PyExc_AssertionError));
	PyErr_Clear();

	PY_OWNED(found, count_by(key, testing_entry(fixtures, "items")));

	TEST_ASSERT_NOT_NULL(found);
	TEST_ASSERT_EQUAL_INT(
		1,
		PyObject_RichCompareBool(found, testing_entry(fixtures, "expected"), Py_EQ)
	);
}

void count_by_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_count_by_reads_the_field_of_a_getter_without_a_call);
}

#endif
