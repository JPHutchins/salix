#include <Python.h>
#include <stdbool.h>

#include "construct.h"
#include "../types.h"

static Py_ssize_t extended_prefix(StructType const * type, Py_ssize_t prefix, PyObject * names);

bool change_names_touch(
	StructType * const type,
	PyObject * const keyword_names,
	Py_ssize_t const change_count,
	Py_ssize_t const field_index
) {
	if (field_index < 0 || keyword_names == NULL) {
		return false;
	}

	for (Py_ssize_t i = 0; i < change_count; ++i) {
		if (names_field(type, field_index, PyTuple_GET_ITEM(keyword_names, i))) {
			return true;
		}
	}

	return false;
}

Py_ssize_t explicit_field_prefix(
	StructType const * const type,
	Py_ssize_t const positional_count,
	PyObject * const keyword_names,
	Py_ssize_t const carried_count
) {
	Py_ssize_t const keyword_count = keyword_names != NULL ? PyTuple_GET_SIZE(keyword_names) : 0;
	Py_ssize_t prefix = Py_MIN(Py_MAX(positional_count, carried_count), type->struct_field_count);
	Py_ssize_t next = 0;

	while (
		next < keyword_count &&
		prefix < type->struct_field_count &&
		(
			PyTuple_GET_ITEM(
				keyword_names,
				next
			) == PyTuple_GET_ITEM(type->struct_field_names, prefix)
		)
	) {
		next += 1;
		prefix += 1;
	}

	return (
		next == keyword_count || prefix == type->struct_field_count ? prefix :
		extended_prefix(type, prefix, keyword_names)
	);
}

static Py_ssize_t extended_prefix(
	StructType const * const type,
	Py_ssize_t prefix,
	PyObject * const names
) {
	enum { FIELDS_PER_PASS = 63 };

	for (Py_ssize_t start = prefix - FIELDS_PER_PASS; prefix - start == FIELDS_PER_PASS;) {
		bool explicit_fields[FIELDS_PER_PASS + 1] = {};

		start = prefix;

		for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(names); i += 1) {
			struct field_lookup const found = find_field(type, PyTuple_GET_ITEM(names, i));

			if (found.tag == FIELD_LOOKUP_ERROR) {
				return -1;
			}

			if (
				found.tag == FIELD_LOOKUP_FOUND &&
				found.index >= start &&
				found.index - start < FIELDS_PER_PASS
			) {
				explicit_fields[found.index - start] = true;
			}
		}

		while (explicit_fields[prefix - start]) {
			prefix += 1;
		}
	}

	return prefix;
}

#ifdef TESTING

#	include "../testing.h"

static char const exceptions_source[] = {
#	embed "../../tests/c/fixtures/construct/exceptions.py" suffix(, '\0')
};

static PyObject * beta_named_instance(void) {
	return testing_fixture(exceptions_source, "beta_named");
}

static void test_the_explicit_prefix_stops_at_the_first_unexplicit_field(void) {
	PyObject * const plain = testing_two_field_instance();
	StructType * const type = struct_type_of(plain);
	PyObject * const beta_name = PyTuple_Pack(1, PyTuple_GET_ITEM(type->struct_field_names, 1));

	TEST_ASSERT_EQUAL_INT(2, explicit_field_prefix(type, 2, NULL, 0));

	PyObject * const named = beta_named_instance();
	TEST_ASSERT_EQUAL_INT(2, explicit_field_prefix(type, 1, beta_name, 0));

	TEST_ASSERT_EQUAL_INT(0, explicit_field_prefix(type, 0, beta_name, 0));

	Py_DECREF(beta_name);
	Py_DECREF(named);
	Py_DECREF(plain);
}

static void test_the_explicit_prefix_counts_carried_positionals(void) {
	PyObject * const instance = testing_two_field_instance();

	TEST_ASSERT_EQUAL_INT(2, explicit_field_prefix(struct_type_of(instance), 0, NULL, 2));

	Py_DECREF(instance);
}

static void test_change_names_touch_answers_for_each_change_shape(void) {
	PyObject * const instance = testing_two_field_instance();
	StructType * const type = struct_type_of(instance);
	PyObject * const beta_name = PyTuple_Pack(1, PyTuple_GET_ITEM(type->struct_field_names, 1));

	TEST_ASSERT_EQUAL_INT(1, change_names_touch(type, beta_name, 1, 1));
	TEST_ASSERT_EQUAL_INT(0, change_names_touch(type, beta_name, 1, 0));
	TEST_ASSERT_EQUAL_INT(0, change_names_touch(type, NULL, 1, 1));
	TEST_ASSERT_EQUAL_INT(0, change_names_touch(type, beta_name, 1, -1));

	Py_DECREF(beta_name);
	Py_DECREF(instance);
}

void explicit_fields_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_the_explicit_prefix_stops_at_the_first_unexplicit_field);
	RUN_TEST(test_the_explicit_prefix_counts_carried_positionals);
	RUN_TEST(test_change_names_touch_answers_for_each_change_shape);
}

#endif
