#include <Python.h>
#include <stdbool.h>

#include "../annotations.h"
#include "fields.h"
#include "../owned.h"
#include "../result.h"
#include "../types.h"

static PyObject * positional_parameter_names(struct field_plan const * plan);

struct parameter_table {
	enum { PARAMETER_TABLE_FAILED, PARAMETER_TABLE_POSITIONAL_FIELDS, PARAMETER_TABLE_BUILT } tag;
	struct parameter_shape * shapes;
	Py_ssize_t positional_count;
};

static struct parameter_table parameter_table_of(
	struct field_plan const * plan,
	PyObject * keyword_only_names
);

char const * const reserved_metadata_names[] = {
	"_struct_fields_",
	"_struct_defaults_",
	"__struct_fields__",
	"__struct_defaults__",
	"_struct_annotations_",
	"_struct_metadata_",
	"__struct_annotations__",
	"__struct_metadata__",
	NULL,
};

char const * reserved_metadata_name_of(PyObject * const name) {
	for (char const * const * reserved = reserved_metadata_names; *reserved != NULL; ++reserved) {
		if (PyUnicode_CompareWithASCIIString(name, *reserved) == 0) {
			return *reserved;
		}
	}

	return NULL;
}

enum result refuse_reserved_name(PyObject * const field_name) {
	char const * const reserved = reserved_metadata_name_of(field_name);

	if (reserved == NULL) {
		return RESULT_OK;
	}

	PyErr_Format(
		PyExc_TypeError,
		"'%s' is reserved for salix's metadata and cannot be a field "
		"or a class-body binding",
		reserved
	);

	return RESULT_ERROR;
}

static PyObject * checked_annotations(PyObject * namespace);

struct field_plan field_plan_build(
	StructType const * const base,
	PyObject * const bases,
	PyObject * const namespace,
	bool const class_keyword_only,
	struct salix_state * const state
) {
	struct field_plan plan = {0};

	PY_OWNED(annotations, checked_annotations(namespace));

	if (annotations == NULL) {
		return plan;
	}

	PY_OWNED(parameter_names, PyList_New(0));
	PY_OWNED(init_var_flags, PyList_New(0));
	PY_OWNED(annotation_values, PyList_New(0));
	PY_OWNED(metadata_values, PyList_New(0));
	PY_OWNED(new_names, PyList_New(0));
	PY_OWNED(default_by_name, PyDict_New());
	PY_OWNED(mro_default_names, PyList_New(0));
	PY_OWNED(empty_extras, PyTuple_New(0));
	PY_OWNED(keyword_only_names, PySet_New(NULL));
	struct parameter_lists const parameters = {
		.names = parameter_names,
		.init_var_flags = init_var_flags,
		.annotations = annotation_values,
		.metadata = metadata_values,
		.keyword_only_names = keyword_only_names,
	};

	if (
		keyword_only_names == NULL ||
		parameter_names == NULL ||
		init_var_flags == NULL ||
		annotation_values == NULL ||
		metadata_values == NULL ||
		new_names == NULL ||
		default_by_name == NULL ||
		mro_default_names == NULL ||
		empty_extras == NULL ||
		append_inherited(base, &parameters, default_by_name, empty_extras) != RESULT_OK ||
		(
			merge_secondary_class_vars(
				bases,
				base,
				&parameters,
				default_by_name,
				empty_extras
			) != RESULT_OK
		)
	) {
		return plan;
	}

	Py_ssize_t const inherited_count = PyList_GET_SIZE(parameter_names);

	if (
		append_declared(
			annotations,
			namespace,
			inherited_count,
			&parameters,
			new_names,
			default_by_name,
			mro_default_names,
			empty_extras,
			class_keyword_only
		) != RESULT_OK
	) {
		return plan;
	}

	struct field_plan plan_built = plan_from_parameters(&parameters, new_names, default_by_name);

	if (plan_built.all_names == NULL) {
		return plan_built;
	}

	PY_OWNED(declared_list, PyDict_Keys(annotations));
	plan_built.declared_names = declared_list != NULL ? PyList_AsTuple(declared_list) : NULL;
	plan_built.declared_annotations = Py_NewRef(annotations);
	plan_built.mro_default_names = PyList_AsTuple(mro_default_names);
	plan_built.default_by_name = Py_NewRef(default_by_name);
	plan_built.state = state;
	struct parameter_table const table = parameter_table_of(&plan_built, keyword_only_names);
	plan_built.parameter_shapes = table.shapes;
	plan_built.positional_count = table.positional_count;
	plan_built.positional_names = (
		table.tag != PARAMETER_TABLE_FAILED ? positional_parameter_names(&plan_built) :
		NULL
	);

	if (
		plan_built.positional_names == NULL ||
		plan_built.declared_names == NULL ||
		plan_built.declared_annotations == NULL ||
		plan_built.mro_default_names == NULL ||
		(PyList_GET_SIZE(mro_default_names) == 0 && plan_defaults(&plan_built) != RESULT_OK)
	) {
		field_plan_clear(&plan_built);
	}

	return plan_built;
}

static PyObject * positional_parameter_names(struct field_plan const * const plan) {
	Py_ssize_t const parameter_count = PyList_GET_SIZE(plan->parameter_names);

	if (plan->positional_count == parameter_count) {
		return PyList_AsTuple(plan->parameter_names);
	}

	PyObject * const positional = PyTuple_New(plan->positional_count);

	if (positional == NULL) {
		return NULL;
	}

	for (Py_ssize_t position = 0, filled = 0; position < parameter_count; position += 1) {
		if (!parameter_shape_at(plan->parameter_shapes, position).keyword_only) {
			PyTuple_SET_ITEM(
				positional,
				filled++,
				Py_NewRef(PyList_GET_ITEM(plan->parameter_names, position))
			);
		}
	}

	return positional;
}

static struct parameter_table parameter_table_of(
	struct field_plan const * const plan,
	PyObject * const keyword_only_names
) {
	Py_ssize_t const parameter_count = PyList_GET_SIZE(plan->parameter_names);

	if (PyTuple_GET_SIZE(plan->init_var_names) == 0 && PySet_GET_SIZE(keyword_only_names) == 0) {
		return (struct parameter_table){
			.tag = PARAMETER_TABLE_POSITIONAL_FIELDS,
			.positional_count = parameter_count,
		};
	}

	struct parameter_shape * const shapes =
		PyMem_New(struct parameter_shape, parameter_count > 0 ? parameter_count : 1);

	if (shapes == NULL) {
		PyErr_NoMemory();

		return (struct parameter_table){.tag = PARAMETER_TABLE_FAILED};
	}

	Py_ssize_t positional_count = 0;

	for (Py_ssize_t position = 0; position < parameter_count; position += 1) {
		int const keyword_only = PySet_Contains(
			keyword_only_names,
			PyList_GET_ITEM(plan->parameter_names, position)
		);

		if (keyword_only < 0) {
			PyMem_Free(shapes);

			return (struct parameter_table){.tag = PARAMETER_TABLE_FAILED};
		}

		shapes[position] = (struct parameter_shape){
			.kind = (
				PyTuple_GET_SIZE(
					plan->init_var_flags
				) > 0 && PyTuple_GET_ITEM(
					plan->init_var_flags,
					position
				) == Py_True ? PARAMETER_INIT_VAR :
				PARAMETER_FIELD
			),
			.keyword_only = keyword_only == 1,
		};
		positional_count += keyword_only == 0;
	}

	return (struct parameter_table){
		.tag = PARAMETER_TABLE_BUILT,
		.shapes = shapes,
		.positional_count = positional_count,
	};
}

void field_plan_clear(struct field_plan * const plan) {
	Py_CLEAR(plan->all_names);
	Py_CLEAR(plan->new_names);
	Py_CLEAR(plan->defaults);
	PyMem_Free(plan->field_default_indices);
	plan->field_default_indices = NULL;
	Py_CLEAR(plan->annotations);
	Py_CLEAR(plan->metadata);
	Py_CLEAR(plan->parameter_names);
	Py_CLEAR(plan->positional_names);
	Py_CLEAR(plan->init_var_flags);
	Py_CLEAR(plan->init_var_names);
	Py_CLEAR(plan->init_var_defaults);
	PyMem_Free(plan->init_var_default_indices);
	plan->init_var_default_indices = NULL;
	Py_CLEAR(plan->init_var_annotations);
	Py_CLEAR(plan->declared_names);
	Py_CLEAR(plan->declared_annotations);
	Py_CLEAR(plan->class_var_positions);
	Py_CLEAR(plan->mro_default_names);
	Py_CLEAR(plan->default_by_name);
	PyMem_Free(plan->parameter_shapes);
	plan->parameter_shapes = NULL;
	plan->positional_count = 0;
}

static PyObject * checked_annotations(PyObject * const namespace) {
	PY_OWNED(annotations, struct_annotations(namespace));

	if (annotations == NULL) {
		return NULL;
	}

	if (PyDict_Check(annotations)) {
		return dict_copy(annotations);
	}

	PyErr_SetString(PyExc_TypeError, "__annotations__ must be a dict");

	return NULL;
}

enum result insert_parameter(
	struct parameter_lists const * const parameters,
	Py_ssize_t const at,
	PyObject * const parameter_name,
	PyObject * const kind_flag,
	PyObject * const annotation,
	PyObject * const metadata
) {
	return (
		(
			PyList_Insert(parameters->names, at, parameter_name) >= 0 &&
			PyList_Insert(parameters->init_var_flags, at, kind_flag) >= 0 &&
			PyList_Insert(parameters->annotations, at, annotation) >= 0 &&
			PyList_Insert(parameters->metadata, at, metadata) >= 0
		) ? RESULT_OK :
		RESULT_ERROR
	);
}

enum result append_parameter(
	struct parameter_lists const * const parameters,
	PyObject * const parameter_name,
	PyObject * const kind_flag,
	PyObject * const annotation,
	PyObject * const metadata
) {
	return insert_parameter(
		parameters,
		PyList_GET_SIZE(parameters->names),
		parameter_name,
		kind_flag,
		annotation,
		metadata
	);
}

struct inheritance_lookup inherited_position(
	PyObject * const parameter_names,
	Py_ssize_t const inherited_count,
	PyObject * const field_name
) {
	for (Py_ssize_t i = 0; i < inherited_count; i += 1) {
		enum inheritance const inherited = PyObject_RichCompareBool(
			field_name,
			PyList_GET_ITEM(parameter_names, i),
			Py_EQ
		);

		if (inherited != INHERITANCE_NEW) {
			return (struct inheritance_lookup){.tag = inherited, .position = i};
		}
	}

	return (struct inheritance_lookup){.tag = INHERITANCE_NEW};
}
