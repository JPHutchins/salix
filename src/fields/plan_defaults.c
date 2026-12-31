#include <Python.h>
#include <stdbool.h>

#include "../construct.h"
#include "fields.h"
#include "../meta.h"
#include "../owned.h"
#include "../result.h"
#include "../types.h"

struct default_table {
	PyObject * defaults;
	Py_ssize_t * indices;
};

static enum result refuse_misordered_parameters(struct field_plan const * plan);
static struct default_table build_defaults(
	struct field_plan const * plan,
	PyObject * names,
	enum parameter_kind kind
);
static PyObject * class_default_of(PyTypeObject * created, PyObject * name);
static PyObject * class_value_in_mro(PyTypeObject * created, PyObject * name);

enum result field_plan_resolve_mro_defaults(
	struct field_plan * const plan,
	PyTypeObject * const created
) {
	if (PyTuple_GET_SIZE(plan->mro_default_names) == 0) {
		return RESULT_OK;
	}

	for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(plan->mro_default_names); i += 1) {
		PyObject * const name = PyTuple_GET_ITEM(plan->mro_default_names, i);
		PY_OWNED(value, class_default_of(created, name));

		if (
			value != NULL ? PyDict_SetItem(plan->default_by_name, name, value) < 0 :
			PyErr_Occurred() != NULL || PyDict_DelItem(plan->default_by_name, name) < 0
		) {
			return RESULT_ERROR;
		}
	}

	return plan_defaults(plan);
}

enum result plan_defaults(struct field_plan * const plan) {
	if (
		PyTuple_GET_SIZE(plan->init_var_names) > 0 &&
		refuse_misordered_parameters(plan) != RESULT_OK
	) {
		return RESULT_ERROR;
	}

	struct default_table const field_table = build_defaults(plan, plan->all_names, PARAMETER_FIELD);
	struct default_table const init_var_table = (
		field_table.defaults != NULL ? build_defaults(
			plan,
			plan->init_var_names,
			PARAMETER_INIT_VAR
		) :
		(struct default_table){0}
	);

	if (init_var_table.defaults == NULL) {
		Py_XDECREF(field_table.defaults);
		PyMem_Free(field_table.indices);

		return RESULT_ERROR;
	}

	plan->defaults = field_table.defaults;
	plan->field_default_indices = field_table.indices;
	plan->init_var_defaults = init_var_table.defaults;
	plan->init_var_default_indices = init_var_table.indices;

	return RESULT_OK;
}

static enum result refuse_misordered_parameters(struct field_plan const * const plan) {
	bool default_seen = false;
	enum parameter_kind first_defaulted_kind = PARAMETER_FIELD;

	for (
		Py_ssize_t position = 0;
		position < PyList_GET_SIZE(plan->parameter_names);
		position += 1
	) {
		PyObject * const parameter_name = PyList_GET_ITEM(plan->parameter_names, position);
		struct parameter_shape const shape = parameter_shape_at(plan->parameter_shapes, position);
		int const has_default = (
			shape.keyword_only ? 0 :
			PyDict_Contains(plan->default_by_name, parameter_name)
		);

		if (has_default < 0) {
			return RESULT_ERROR;
		}

		if (has_default == 1) {
			first_defaulted_kind = default_seen ? first_defaulted_kind : shape.kind;
			default_seen = true;
		} else if (default_seen && !shape.keyword_only) {
			PyErr_Format(
				PyExc_TypeError,
				"non-default %s '%U' follows %s with a default",
				shape.kind == PARAMETER_INIT_VAR ? "InitVar" : "field",
				parameter_name,
				first_defaulted_kind == PARAMETER_INIT_VAR ? "an InitVar" : "a field"
			);

			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

static struct default_table build_defaults(
	struct field_plan const * const plan,
	PyObject * const names,
	enum parameter_kind const kind
) {
	Py_ssize_t const count = PySequence_Fast_GET_SIZE(names);
	Py_ssize_t * const indices = PyMem_New(Py_ssize_t, count > 0 ? count : 1);

	if (indices == NULL) {
		PyErr_NoMemory();

		return (struct default_table){0};
	}

	Py_ssize_t ordinal = 0;
	Py_ssize_t first_default = count;
	bool positional_default_seen = false;

	for (
		Py_ssize_t position = 0;
		position < PyList_GET_SIZE(plan->parameter_names) && ordinal < count;
		++position
	) {
		struct parameter_shape const shape = parameter_shape_at(plan->parameter_shapes, position);

		if (shape.kind != kind) {
			continue;
		}

		PyObject * const name = PyList_GET_ITEM(plan->parameter_names, position);
		int const has_default = PyDict_Contains(plan->default_by_name, name);

		if (has_default < 0) {
			PyMem_Free(indices);

			return (struct default_table){0};
		}

		if (has_default == 0 && !shape.keyword_only && positional_default_seen) {
			PyMem_Free(indices);

			if (refuse_reserved_name(name) != RESULT_OK) {
				return (struct default_table){0};
			}

			PyErr_Format(
				PyExc_TypeError,
				"non-default field '%U' follows a field with a default",
				name
			);

			return (struct default_table){0};
		}

		positional_default_seen = (
			positional_default_seen ||
			(has_default == 1 && !shape.keyword_only)
		);
		first_default = has_default == 1 && first_default == count ? ordinal : first_default;
		indices[ordinal] = has_default == 1 ? ordinal - first_default : NO_DEFAULT;
		ordinal += 1;
	}

	PyObject * const defaults = PyTuple_New(count - first_default);

	if (defaults == NULL) {
		PyMem_Free(indices);

		return (struct default_table){0};
	}

	for (Py_ssize_t i = first_default; i < count; ++i) {
		PY_OWNED(
			value,
			(
				indices[i] != NO_DEFAULT ?
					dict_value_ref(plan->default_by_name, PySequence_Fast_GET_ITEM(names, i)) :
				Py_NewRef(plan->state->missing)
			)
		);
		PyObject * const stored = (
			value == NULL ? NULL :
			indices[i] != NO_DEFAULT ? struct_default_copy(
				(struct copy_request){.state = plan->state},
				value
			) :
			Py_NewRef(value)
		);

		if (stored == NULL) {
			Py_DECREF(defaults);
			PyMem_Free(indices);

			return (struct default_table){0};
		}

		PyTuple_SET_ITEM(defaults, i - first_default, stored);
	}

	return (struct default_table){.defaults = defaults, .indices = indices};
}

static PyObject * class_default_of(PyTypeObject * const created, PyObject * const name) {
	PY_MOVABLE(found, class_value_in_mro(created, name));

	if (found == NULL) {
		return NULL;
	}

	descrgetfunc const bind = Py_TYPE(found)->tp_descr_get;
	PY_MOVABLE(value, bind != NULL ? bind(found, NULL, (PyObject *) created) : py_move(&found));

	if (value == NULL && !PyErr_Occurred()) {
		PyErr_Format(
			PyExc_SystemError,
			"%.200s.__get__ returned NULL without setting an exception",
			Py_TYPE(found)->tp_name
		);
	}

	return value != NULL && PyObject_TypeCheck(value, &PyMemberDescr_Type) ? NULL : py_move(&value);
}

static PyObject * class_value_in_mro(PyTypeObject * const created, PyObject * const name) {
	PY_OWNED(mro, Py_NewRef(created->tp_mro));

	for (Py_ssize_t i = 1; i < PyTuple_GET_SIZE(mro); i += 1) {
		PY_OWNED(entry_dict, struct_type_dict((PyTypeObject *) PyTuple_GET_ITEM(mro, i)));

		if (entry_dict == NULL) {
			return NULL;
		}

		PY_MOVABLE(value, dict_value_ref(entry_dict, name));

		if (value != NULL || PyErr_Occurred()) {
			return py_move(&value);
		}
	}

	return NULL;
}

#ifdef TESTING

#	include "../testing.h"

static PyObject * names_of(char const * const * const names, Py_ssize_t const count) {
	PyObject * const list = PyList_New(0);

	for (Py_ssize_t i = 0; i < count; ++i) {
		PyObject * const name = PyUnicode_FromString(names[i]);

		PyList_Append(list, name);
		Py_DECREF(name);
	}

	return list;
}

static PyObject * defaults_for(char const * const * const names, Py_ssize_t const count) {
	PyObject * const mapping = PyDict_New();

	for (Py_ssize_t i = 0; i < count; ++i) {
		PyObject * const value = PyLong_FromSsize_t(i);

		PyDict_SetItemString(mapping, names[i], value);
		Py_DECREF(value);
	}

	return mapping;
}

static struct field_plan plan_over(
	PyObject * const parameter_names,
	PyObject * const default_by_name,
	struct parameter_shape * const shapes
) {
	static struct salix_state state = {.missing = Py_None};

	return (struct field_plan){
		.parameter_names = parameter_names,
		.default_by_name = default_by_name,
		.state = &state,
		.parameter_shapes = shapes,
	};
}

static void test_no_defaults_produces_an_empty_tuple(void) {
	char const * const names[] = {"a", "b"};
	PyObject * const all_names = names_of(names, 2);
	PyObject * const by_name = defaults_for(names, 0);
	struct field_plan const plan = plan_over(all_names, by_name, NULL);
	struct default_table const table = build_defaults(&plan, all_names, PARAMETER_FIELD);

	TEST_ASSERT_NOT_NULL(table.defaults);
	TEST_ASSERT_EQUAL_INT(0, PyTuple_GET_SIZE(table.defaults));
	TEST_ASSERT_EQUAL_INT(NO_DEFAULT, table.indices[0]);
	TEST_ASSERT_EQUAL_INT(NO_DEFAULT, table.indices[1]);

	Py_DECREF(table.defaults);
	PyMem_Free(table.indices);
	Py_DECREF(by_name);
	Py_DECREF(all_names);
}

static void test_only_the_trailing_run_becomes_defaults(void) {
	char const * const names[] = {"a", "b", "c"};
	char const * const defaulted[] = {"b", "c"};
	PyObject * const all_names = names_of(names, 3);
	PyObject * const by_name = defaults_for(defaulted, 2);
	struct field_plan const plan = plan_over(all_names, by_name, NULL);
	struct default_table const table = build_defaults(&plan, all_names, PARAMETER_FIELD);

	TEST_ASSERT_NOT_NULL(table.defaults);
	TEST_ASSERT_EQUAL_INT(2, PyTuple_GET_SIZE(table.defaults));
	TEST_ASSERT_EQUAL_INT(NO_DEFAULT, table.indices[0]);
	TEST_ASSERT_EQUAL_INT(0, table.indices[1]);
	TEST_ASSERT_EQUAL_INT(1, table.indices[2]);
	TEST_ASSERT_EQUAL_INT(1, PyLong_AsLong(PyTuple_GET_ITEM(table.defaults, table.indices[2])));

	Py_DECREF(table.defaults);
	PyMem_Free(table.indices);
	Py_DECREF(by_name);
	Py_DECREF(all_names);
}

static void test_a_required_keyword_only_field_inside_the_trailing_defaults_holds_the_sentinel(
	void
) {
	char const * const names[] = {"a", "b", "c"};
	char const * const defaulted[] = {"a", "c"};
	PyObject * const all_names = names_of(names, 3);
	PyObject * const by_name = defaults_for(defaulted, 2);
	struct parameter_shape shapes[] = {
		{.kind = PARAMETER_FIELD},
		{.kind = PARAMETER_FIELD, .keyword_only = true},
		{.kind = PARAMETER_FIELD},
	};
	struct field_plan const plan = plan_over(all_names, by_name, shapes);
	struct default_table const table = build_defaults(&plan, all_names, PARAMETER_FIELD);

	TEST_ASSERT_NOT_NULL(table.defaults);
	TEST_ASSERT_EQUAL_INT(3, PyTuple_GET_SIZE(table.defaults));
	TEST_ASSERT_EQUAL_INT(0, PyLong_AsLong(PyTuple_GET_ITEM(table.defaults, 0)));
	TEST_ASSERT_EQUAL_PTR(Py_None, PyTuple_GET_ITEM(table.defaults, 1));
	TEST_ASSERT_EQUAL_INT(1, PyLong_AsLong(PyTuple_GET_ITEM(table.defaults, 2)));
	TEST_ASSERT_EQUAL_INT(0, table.indices[0]);
	TEST_ASSERT_EQUAL_INT(NO_DEFAULT, table.indices[1]);
	TEST_ASSERT_EQUAL_INT(2, table.indices[2]);

	Py_DECREF(table.defaults);
	PyMem_Free(table.indices);
	Py_DECREF(by_name);
	Py_DECREF(all_names);
}

static void test_each_kind_reads_only_its_own_parameters(void) {
	char const * const parameter_names[] = {"a", "x", "b"};
	char const * const field_names[] = {"a", "b"};
	char const * const init_var_names[] = {"x"};
	char const * const defaulted[] = {"x", "b"};
	PyObject * const parameters = names_of(parameter_names, 3);
	PyObject * const fields = names_of(field_names, 2);
	PyObject * const init_vars = names_of(init_var_names, 1);
	PyObject * const by_name = defaults_for(defaulted, 2);
	struct parameter_shape shapes[] = {
		{.kind = PARAMETER_FIELD},
		{.kind = PARAMETER_INIT_VAR},
		{.kind = PARAMETER_FIELD},
	};
	struct field_plan const plan = plan_over(parameters, by_name, shapes);
	struct default_table const field_table = build_defaults(&plan, fields, PARAMETER_FIELD);
	struct default_table const init_var_table =
		build_defaults(&plan, init_vars, PARAMETER_INIT_VAR);

	TEST_ASSERT_NOT_NULL(field_table.defaults);
	TEST_ASSERT_NOT_NULL(init_var_table.defaults);
	TEST_ASSERT_EQUAL_INT(1, PyTuple_GET_SIZE(field_table.defaults));
	TEST_ASSERT_EQUAL_INT(NO_DEFAULT, field_table.indices[0]);
	TEST_ASSERT_EQUAL_INT(0, field_table.indices[1]);
	TEST_ASSERT_EQUAL_INT(1, PyLong_AsLong(PyTuple_GET_ITEM(field_table.defaults, 0)));
	TEST_ASSERT_EQUAL_INT(1, PyTuple_GET_SIZE(init_var_table.defaults));
	TEST_ASSERT_EQUAL_INT(0, init_var_table.indices[0]);
	TEST_ASSERT_EQUAL_INT(0, PyLong_AsLong(PyTuple_GET_ITEM(init_var_table.defaults, 0)));

	Py_DECREF(field_table.defaults);
	PyMem_Free(field_table.indices);
	Py_DECREF(init_var_table.defaults);
	PyMem_Free(init_var_table.indices);
	Py_DECREF(by_name);
	Py_DECREF(init_vars);
	Py_DECREF(fields);
	Py_DECREF(parameters);
}

static void test_a_required_field_after_a_default_is_rejected(void) {
	char const * const names[] = {"a", "b"};
	char const * const defaulted[] = {"a"};
	PyObject * const all_names = names_of(names, 2);
	PyObject * const by_name = defaults_for(defaulted, 1);
	struct field_plan const plan = plan_over(all_names, by_name, NULL);
	struct default_table const table = build_defaults(&plan, all_names, PARAMETER_FIELD);

	TEST_ASSERT_NULL(table.defaults);
	TEST_ASSERT_NULL(table.indices);
	TEST_ASSERT_TRUE(PyErr_ExceptionMatches(PyExc_TypeError));

	PyErr_Clear();
	Py_DECREF(by_name);
	Py_DECREF(all_names);
}

static PyObject * silent_descriptor_get(PyObject * self, PyObject * instance, PyObject * owner) {
	return NULL;
}

static PyTypeObject SilentDescriptorType = {
	PyVarObject_HEAD_INIT(NULL, 0)
	.tp_name = "tests.SilentDescriptor",
	.tp_basicsize = sizeof(PyObject),
	.tp_flags = Py_TPFLAGS_DEFAULT,
	.tp_new = PyType_GenericNew,
	.tp_descr_get = silent_descriptor_get,
};

static PyObject * struct_class_of(
	PyObject * const struct_base,
	char const * const name,
	PyObject * const bases,
	PyObject * const namespace
) {
	PY_OWNED(class_name, PyUnicode_FromString(name));
	PY_OWNED(arguments, class_name != NULL ? PyTuple_Pack(3, class_name, bases, namespace) : NULL);

	return (
		arguments != NULL ? PyObject_Call((PyObject *) Py_TYPE(struct_base), arguments, NULL) :
		NULL
	);
}

static void test_a_class_var_whose_get_returns_null_without_an_error_fails_the_redeclaration(void) {
	TEST_ASSERT_EQUAL_INT(0, PyType_Ready(&SilentDescriptorType));

	PY_OWNED(salix, PyImport_ImportModule("salix"));
	PY_OWNED(typing, PyImport_ImportModule("typing"));
	TEST_ASSERT_NOT_NULL(salix);
	TEST_ASSERT_NOT_NULL(typing);

	PY_OWNED(struct_base, PyObject_GetAttrString(salix, "Struct"));
	PY_OWNED(class_var, PyObject_GetAttrString(typing, "ClassVar"));
	TEST_ASSERT_NOT_NULL(struct_base);
	TEST_ASSERT_NOT_NULL(class_var);

	PY_OWNED(class_var_of_object, PyObject_GetItem(class_var, (PyObject *) &PyBaseObject_Type));
	PY_OWNED(silent, PyObject_CallNoArgs((PyObject *) &SilentDescriptorType));
	TEST_ASSERT_NOT_NULL(class_var_of_object);
	TEST_ASSERT_NOT_NULL(silent);

	PY_OWNED(base_annotations, Py_BuildValue("{sO}", "x", class_var_of_object));
	TEST_ASSERT_NOT_NULL(base_annotations);
	PY_OWNED(
		base_namespace,
		Py_BuildValue("{sOsO}", "__annotations__", base_annotations, "x", silent)
	);
	PY_OWNED(struct_bases, PyTuple_Pack(1, struct_base));
	TEST_ASSERT_NOT_NULL(base_namespace);
	TEST_ASSERT_NOT_NULL(struct_bases);

	PY_OWNED(base, struct_class_of(struct_base, "Base", struct_bases, base_namespace));
	TEST_ASSERT_NOT_NULL(base);

	PY_OWNED(sub_annotations, Py_BuildValue("{sO}", "x", (PyObject *) &PyLong_Type));
	TEST_ASSERT_NOT_NULL(sub_annotations);
	PY_OWNED(sub_namespace, Py_BuildValue("{sO}", "__annotations__", sub_annotations));
	PY_OWNED(sub_bases, PyTuple_Pack(1, base));
	TEST_ASSERT_NOT_NULL(sub_namespace);
	TEST_ASSERT_NOT_NULL(sub_bases);

	PY_OWNED(sub, struct_class_of(struct_base, "Sub", sub_bases, sub_namespace));
	TEST_ASSERT_NULL(sub);
	TEST_ASSERT_TRUE(PyErr_ExceptionMatches(PyExc_SystemError));
	PyErr_Clear();
}

void fields_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_no_defaults_produces_an_empty_tuple);
	RUN_TEST(test_only_the_trailing_run_becomes_defaults);
	RUN_TEST(test_a_required_keyword_only_field_inside_the_trailing_defaults_holds_the_sentinel);
	RUN_TEST(test_each_kind_reads_only_its_own_parameters);
	RUN_TEST(test_a_required_field_after_a_default_is_rejected);
	RUN_TEST(test_a_class_var_whose_get_returns_null_without_an_error_fails_the_redeclaration);
}

#endif
