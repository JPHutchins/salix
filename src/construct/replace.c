#include <Python.h>

#include "construct.h"
#include "../mixin/exception_state.h"
#include "../owned.h"
#include "../result.h"
#include "../types.h"

static PyObject * missing_init_var_error(void) {
#if PY_VERSION_HEX >= 0x030D0000
	return PyExc_TypeError;
#else
	return PyExc_ValueError;
#endif
}

static enum result require_init_vars(
	StructType const * const type,
	PyObject * const keyword_names
) {
	for (Py_ssize_t i = 0; i < type->struct_init_var_count; i += 1) {
		PyObject * const init_var_name = PyTuple_GET_ITEM(type->struct_init_var_names, i);
		int const supplied = (
			keyword_names != NULL ? PySequence_Contains(keyword_names, init_var_name) :
			0
		);
		int const given = supplied != 0 ? supplied : struct_init_var_default(type, i) != NULL;

		if (given < 0) {
			return RESULT_ERROR;
		}

		if (given == 0) {
			PyErr_Format(
				missing_init_var_error(),
				"InitVar '%U' must be specified with replace()",
				init_var_name
			);

			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

static enum result accept_change_name(StructType const * const type, PyObject * const name) {
	struct field_lookup const field = find_field(type, name);

	switch (field.tag) {
		case FIELD_LOOKUP_ERROR:
			return RESULT_ERROR;
		case FIELD_LOOKUP_FOUND:
			return RESULT_OK;
		case FIELD_LOOKUP_MISSING:
			break;
	}

	struct field_lookup const init_var = find_init_var(type, name);

	switch (init_var.tag) {
		case FIELD_LOOKUP_ERROR:
			return RESULT_ERROR;
		case FIELD_LOOKUP_FOUND:
			return RESULT_OK;
		case FIELD_LOOKUP_MISSING:
			break;
	}

	return named_field(type, name).tag == FIELD_LOOKUP_FOUND ? RESULT_OK : RESULT_ERROR;
}

static PyObject * replace_with_init_vars(
	StructType * const type,
	PyObject * const self,
	PyObject * const * const arguments,
	PyObject * const keyword_names
) {
	PY_MOVABLE(copy, allocated_struct_copy(type));

	if (copy == NULL) {
		return NULL;
	}

	PY_OWNED(post_init_arguments, post_init_arguments_for(type, copy));

	if (
		post_init_arguments == NULL ||
		bind_parameters(type, copy, post_init_arguments, arguments, 0, keyword_names) != RESULT_OK
	) {
		return NULL;
	}

	PY_MOVABLE(source_dict, NULL);
	struct_slots_copy_into(type, self, copy, &source_dict);

	return (
		(
			fill_init_var_defaults(type, post_init_arguments) == RESULT_OK &&
			run_post_init_with(type, post_init_arguments) == RESULT_OK &&
			(source_dict == NULL || struct_dict_copy_merged(source_dict, copy) >= 0)
		) ? py_move(&copy) :
		NULL
	);
}

static bool replacing_can_run_user_code(StructType * const type) {
	return (
		allocating_collects ||
		type->struct_own_init ||
		type->struct_post_init != NULL ||
		type->struct_init_var_count > 0 ||
		is_exception_struct(&type->heap_type.ht_type)
	);
}

PyObject * Struct_replace(
	PyObject * const self,
	PyObject * const * const arguments,
	Py_ssize_t const nargs,
	PyObject * const keyword_names
) {
	if (nargs != 0) {
		PyErr_Format(
			PyExc_TypeError,
			"%s.__replace__() takes exactly one positional argument (%zd given)",
			Py_TYPE(self)->tp_name,
			nargs
		);

		return NULL;
	}

	if (!is_struct(self)) {
		PyErr_Format(PyExc_TypeError, "%s object is not replaceable", Py_TYPE(self)->tp_name);

		return NULL;
	}

	StructType * const type = struct_type_of(self);
	PY_OWNED(held_class, replacing_can_run_user_code(type) ? Py_NewRef((PyObject *) type) : NULL);
	Py_ssize_t const change_count = keyword_names != NULL ? PyTuple_GET_SIZE(keyword_names) : 0;

	if (type->struct_cannot_create) {
		PyErr_Format(PyExc_TypeError, "cannot create '%.100s' instances", struct_type_name(type));

		return NULL;
	}

	if (refused_until_created(type, "replace")) {
		return NULL;
	}

	if (type->struct_init_var_count > 0 && require_init_vars(type, keyword_names) != RESULT_OK) {
		return NULL;
	}

	if (change_count == 0 && type->struct_options.frozen) {
		return Py_NewRef(self);
	}

	PyTypeObject * const cls = &type->heap_type.ht_type;

	if (type->struct_own_init) {
		if (
			!type->struct_family_owned &&
			!type->struct_group_family &&
			refuse_a_builtin_init(type, "replace()") != RESULT_OK
		) {
			return NULL;
		}

		for (Py_ssize_t i = 0; i < change_count; ++i) {
			if (accept_change_name(type, PyTuple_GET_ITEM(keyword_names, i)) != RESULT_OK) {
				return NULL;
			}
		}

		PY_OWNED(values, PyTuple_New(type->struct_field_count));

		if (values == NULL) {
			return NULL;
		}

		struct_slots_ref_into(type, self, &PyTuple_GET_ITEM(values, 0), NULL);

		PY_MOVABLE(replaced, NULL);

		if (type->struct_family_owned || type->struct_group_family) {
			PY_MOVABLE(positionals, exception_args_of(self));

			if (positionals == NULL) {
				positionals = PyTuple_New(0);
			}

			if (positionals == NULL) {
				return NULL;
			}

			bool const carries_state = (
				!type->struct_group_family &&
				(
					cls->tp_init == Struct_init_wrapper ||
					cls->tp_init == type->struct_installed_init
				) &&
				!runs_an_author_new(cls)
			);
			bool allocated_route = false;

			if (
				PyTuple_GET_SIZE(positionals) > 0 &&
				(!carries_state || has_an_extension_base(cls))
			) {
				replaced = cls->tp_new(cls, positionals, NULL);

				if (
					replaced == NULL &&
					PyErr_ExceptionMatches(PyExc_TypeError) &&
					!type->struct_author_new
				) {
					PyErr_Clear();
					allocated_route = true;
					replaced = allocated_struct_copy(type);
				} else if (replaced != NULL && !PyObject_TypeCheck(replaced, cls)) {
					PyErr_Format(
						PyExc_TypeError,
						"%s.__new__(%s) is not safe, use %s.__new__()",
						Py_TYPE(replaced)->tp_name,
						cls->tp_name,
						cls->tp_name
					);
					Py_CLEAR(replaced);
				} else if (replaced != NULL) {
					if (cls->tp_init != NULL && cls->tp_init(replaced, positionals, NULL) < 0) {
						Py_CLEAR(replaced);
					}
				}
			} else {
				allocated_route = true;
				replaced = allocated_struct_copy(type);
			}

			if (replaced != NULL) {
				struct_slots_set_from(type, replaced, values);

				for (Py_ssize_t i = 0; i < change_count; ++i) {
					struct field_lookup const found = find_field(
						type,
						PyTuple_GET_ITEM(keyword_names, i)
					);

					if (found.tag != FIELD_LOOKUP_FOUND) {
						return NULL;
					}

					Py_XSETREF(
						*struct_slot(type, replaced, found.index),
						Py_NewRef(arguments[nargs + i])
					);
				}
#if PY_VERSION_HEX >= 0x030B0000
				if (type->struct_group_family) {
					PyBaseExceptionGroupObject * const source_group =
						(PyBaseExceptionGroupObject *) self;

					if (
						change_names_touch(
							type,
							keyword_names,
							change_count,
							type->struct_exceptions_index
						)
					) {
						if (
							group_members_from_fields(
								type,
								replaced,
								type->struct_message_index >= 0 ? NULL :
								Py_XNewRef(source_group->msg)
							) != RESULT_OK
						) {
							return NULL;
						}

						if (store_group_args(type, replaced, false) != RESULT_OK) {
							return NULL;
						}
					} else if (allocated_route) {
						if (
							set_exception_args_from_original(
								type,
								replaced,
								self,
								NULL,
								NULL
							) != RESULT_OK
						) {
							return NULL;
						}

						if (
							carry_group_members(
								type,
								replaced,
								source_group->msg,
								source_group->excs,
								self,
								NULL,
								NULL
							) != RESULT_OK
						) {
							return NULL;
						}
					}
				} else
#endif
				if (allocated_route || carries_state) {
					if (carry_exception_state(type, replaced, self, NULL, NULL) != RESULT_OK) {
						return NULL;
					}
				}
			}
		} else {
			PY_OWNED(changed, PyDict_New());

			if (changed == NULL) {
				return NULL;
			}

			for (Py_ssize_t i = 0; i < type->struct_field_count; ++i) {
				PyObject * const value = PyTuple_GET_ITEM(values, i);

				if (value == NULL) {
					continue;
				}

				PyObject * const name = PyTuple_GET_ITEM(type->struct_field_names, i);
				int const present = PyDict_Contains(changed, name);

				if (present < 0) {
					return NULL;
				}

				if (present == 0 && PyDict_SetItem(changed, name, value) < 0) {
					return NULL;
				}
			}

			for (Py_ssize_t i = 0; i < change_count; ++i) {
				if (
					PyDict_SetItem(
						changed,
						PyTuple_GET_ITEM(keyword_names, i),
						arguments[nargs + i]
					) < 0
				) {
					return NULL;
				}
			}

			PY_OWNED(no_arguments, PyTuple_New(0));

			if (no_arguments == NULL) {
				return NULL;
			}

			replaced = PyObject_Call((PyObject *) cls, no_arguments, changed);
		}

		if (replaced == NULL) {
			return NULL;
		}

		if (!PyObject_TypeCheck(replaced, cls)) {
			PyErr_SetString(
				PyExc_SystemError,
				"salix internal error: the replace construction returned a different type"
			);

			return NULL;
		}

		if (!type->struct_family_owned) {
			for (Py_ssize_t i = 0; i < type->struct_field_count; ++i) {
				PyObject * const value = PyTuple_GET_ITEM(values, i);
				PyObject * * const slot = struct_slot(type, replaced, i);

				if (value != NULL && *slot == NULL) {
					*slot = Py_NewRef(value);
				}
			}
		}

		PY_MOVABLE(source_dict, NULL);
		struct_slots_copy_into(type, self, replaced, &source_dict);

		if (source_dict != NULL && struct_dict_copy_merged(source_dict, replaced) < 0) {
			return NULL;
		}

		return py_move(&replaced);
	}

	if (type->struct_init_var_count > 0) {
		return replace_with_init_vars(type, self, arguments, keyword_names);
	}

	PY_MOVABLE(copy, allocated_struct_copy(type));

	if (copy == NULL) {
		return NULL;
	}

	if (bind_keywords(type, copy, arguments, 0, keyword_names) != RESULT_OK) {
		return NULL;
	}

	PY_MOVABLE(source_dict, NULL);
	struct_slots_copy_into(type, self, copy, &source_dict);

#if PY_VERSION_HEX >= 0x030B0000
	if (type->struct_group_family) {
		PyBaseExceptionGroupObject * const source_group = (PyBaseExceptionGroupObject *) self;

		if (change_names_touch(type, keyword_names, change_count, type->struct_exceptions_index)) {
			if (
				group_members_from_fields(
					type,
					copy,
					type->struct_message_index >= 0 ? NULL : Py_XNewRef(source_group->msg)
				) != RESULT_OK
			) {
				return NULL;
			}
		} else if (
			carry_group_members(
				type,
				copy,
				source_group->msg,
				source_group->excs,
				self,
				NULL,
				NULL
			) != RESULT_OK
		) {
			return NULL;
		}
	}
#endif

	bool const is_exception = is_exception_struct(cls);

	if (
		is_exception &&
		!type->struct_group_family &&
		(type->struct_field_count == 0 || !runs_an_author_new(cls)) &&
		carry_exception_state(type, copy, self, NULL, NULL) != RESULT_OK
	) {
		return NULL;
	}

	Py_ssize_t const explicit_count = (
		is_exception ? explicit_field_prefix(
			type,
			0,
			keyword_names,
			carried_payload_count(type, self)
		) :
		0
	);

	if (explicit_count < 0) {
		return NULL;
	}

	if (
		(
			is_exception &&
			set_exception_args_from_fields(type, copy, explicit_count) != RESULT_OK
		) ||
		run_post_init(type, copy) != RESULT_OK ||
		(
			type->struct_post_init != NULL &&
			set_exception_args_from_fields(type, copy, explicit_count) != RESULT_OK
		)
	) {
		return NULL;
	}

#if PY_VERSION_HEX >= 0x030B0000
	if (type->struct_group_family) {
		if (store_group_args(type, copy, false) != RESULT_OK) {
			return NULL;
		}
	}
#endif

	if (source_dict != NULL && struct_dict_copy_merged(source_dict, copy) < 0) {
		return NULL;
	}

	return py_move(&copy);
}

#ifdef TESTING

#	include "../testing.h"

static char const points_source[] = {
#	embed "../../tests/c/fixtures/construct/points.py" suffix(, '\0')
};

static char const families_source[] = {
#	embed "../../tests/c/fixtures/construct/families.py" suffix(, '\0')
};

static void test_a_replace_changes_only_the_named_field(void) {
	PyObject * const fixtures = testing_evaluate(points_source);
	PyObject * const replaced = Struct_replace(
		testing_entry(fixtures, "replaceable"),
		(PyObject * const []){testing_entry(fixtures, "first")},
		0,
		testing_entry(fixtures, "keyword_y")
	);

	TEST_ASSERT_NOT_NULL(replaced);
	TEST_ASSERT_NOT_EQUAL(testing_entry(fixtures, "replaceable"), replaced);
	TEST_ASSERT_EQUAL_PTR(
		testing_entry(fixtures, "original_x"),
		*struct_slot(struct_type_of(replaced), replaced, 0)
	);
	TEST_ASSERT_EQUAL_PTR(
		testing_entry(fixtures, "first"),
		*struct_slot(struct_type_of(replaced), replaced, 1)
	);
	TEST_ASSERT_EQUAL_PTR(
		testing_entry(fixtures, "original_y"),
		*struct_slot(struct_type_of(replaced), testing_entry(fixtures, "replaceable"), 1)
	);

	Py_DECREF(replaced);
	Py_DECREF(fixtures);
}

static void test_a_family_replace_reconstructs_from_the_source_payload(void) {
	PyObject * const fixtures = testing_evaluate(families_source);
	PyObject * const replaced = Struct_replace(
		testing_entry(fixtures, "file_error"),
		(PyObject * const []){testing_entry(fixtures, "code_change")},
		0,
		testing_entry(fixtures, "keyword_code")
	);

	TEST_ASSERT_NOT_NULL(replaced);

	PyObject * const errno_value = PyObject_GetAttrString(replaced, "errno");

	TEST_ASSERT_NOT_NULL(errno_value);
	TEST_ASSERT_EQUAL_INT(2, PyLong_AsLong(errno_value));
	TEST_ASSERT_EQUAL_PTR(
		testing_entry(fixtures, "code_change"),
		*struct_slot(struct_type_of(replaced), replaced, 0)
	);

	Py_DECREF(errno_value);
	Py_DECREF(replaced);
	Py_DECREF(fixtures);
}

static void test_a_replace_refuses_a_positional_argument(void) {
	PyObject * const fixtures = testing_evaluate(points_source);

	TEST_ASSERT_NULL(
		Struct_replace(
			testing_entry(fixtures, "replaceable"),
			(PyObject * const []){testing_entry(fixtures, "first")},
			1,
			NULL
		)
	);
	TEST_ASSERT_TRUE(PyErr_ExceptionMatches(PyExc_TypeError));
	PyErr_Clear();

	Py_DECREF(fixtures);
}

static void test_a_replace_refuses_a_name_that_is_not_a_field(void) {
	PyObject * const fixtures = testing_evaluate(points_source);

	TEST_ASSERT_NULL(
		Struct_replace(
			testing_entry(fixtures, "replaceable"),
			(PyObject * const []){testing_entry(fixtures, "first")},
			0,
			testing_entry(fixtures, "keyword_z")
		)
	);
	TEST_ASSERT_TRUE(PyErr_ExceptionMatches(PyExc_TypeError));
	PyErr_Clear();

	Py_DECREF(fixtures);
}

static void test_a_replace_refuses_a_receiver_that_is_not_a_struct(void) {
	PyObject * const fixtures = testing_evaluate(points_source);

	TEST_ASSERT_NULL(Struct_replace(testing_entry(fixtures, "not_a_struct"), NULL, 0, NULL));
	TEST_ASSERT_TRUE(PyErr_ExceptionMatches(PyExc_TypeError));
	PyErr_Clear();

	Py_DECREF(fixtures);
}

void replace_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_a_replace_changes_only_the_named_field);
	RUN_TEST(test_a_family_replace_reconstructs_from_the_source_payload);
	RUN_TEST(test_a_replace_refuses_a_positional_argument);
	RUN_TEST(test_a_replace_refuses_a_name_that_is_not_a_field);
	RUN_TEST(test_a_replace_refuses_a_receiver_that_is_not_a_struct);
}

#endif
