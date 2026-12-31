#include <Python.h>
#include <stdbool.h>

#include "fields.h"
#include "../owned.h"
#include "../result.h"
#include "../types.h"

static struct field_plan plan_from_kept_parameters(
	struct parameter_lists const * parameters,
	PyObject * new_names
);
static PyObject * kind_filtered_tuple(
	PyObject * values,
	PyObject * init_var_flags,
	bool init_vars,
	bool has_init_vars
);
static PyObject * kind_filtered(
	PyObject * values,
	PyObject * init_var_flags,
	bool init_vars,
	bool has_init_vars
);
static PyObject * without_removed(PyObject * values, PyObject * init_var_flags);
static PyObject * class_var_positions_of(
	struct parameter_lists const * parameters,
	PyObject * default_by_name
);

struct field_plan plan_from_parameters(
	struct parameter_lists const * const parameters,
	PyObject * const new_names,
	PyObject * const default_by_name
) {
	int const has_removed = PySequence_Contains(parameters->init_var_flags, Py_None);

	if (has_removed < 0) {
		return (struct field_plan){0};
	}

	if (has_removed == 1) {
		PY_OWNED(kept_names, without_removed(parameters->names, parameters->init_var_flags));
		PY_OWNED(
			kept_annotations,
			without_removed(parameters->annotations, parameters->init_var_flags)
		);
		PY_OWNED(kept_metadata, without_removed(parameters->metadata, parameters->init_var_flags));
		PY_OWNED(
			kept_flags,
			without_removed(parameters->init_var_flags, parameters->init_var_flags)
		);

		if (
			kept_names == NULL ||
			kept_annotations == NULL ||
			kept_metadata == NULL ||
			kept_flags == NULL
		) {
			return (struct field_plan){0};
		}

		struct field_plan plan = plan_from_kept_parameters(
			&(struct parameter_lists){
				.names = kept_names,
				.init_var_flags = kept_flags,
				.annotations = kept_annotations,
				.metadata = kept_metadata,
			},
			new_names
		);

		if (plan.all_names == NULL) {
			return plan;
		}

		plan.class_var_positions = class_var_positions_of(parameters, default_by_name);

		if (plan.class_var_positions == NULL) {
			field_plan_clear(&plan);
		}

		return plan;
	}

	return plan_from_kept_parameters(parameters, new_names);
}

static struct field_plan plan_from_kept_parameters(
	struct parameter_lists const * const parameters,
	PyObject * const new_names
) {
	int const has_init_vars = PySequence_Contains(parameters->init_var_flags, Py_True);

	if (has_init_vars < 0) {
		return (struct field_plan){0};
	}

	PY_MOVABLE(
		all_names,
		kind_filtered(parameters->names, parameters->init_var_flags, false, has_init_vars)
	);
	PY_OWNED(
		init_var_name_list,
		kind_filtered(parameters->names, parameters->init_var_flags, true, has_init_vars)
	);
	struct field_plan plan = {
		.annotations = kind_filtered_tuple(
			parameters->annotations,
			parameters->init_var_flags,
			false,
			has_init_vars
		),
		.metadata = kind_filtered_tuple(
			parameters->metadata,
			parameters->init_var_flags,
			false,
			has_init_vars
		),
		.parameter_names = Py_NewRef(parameters->names),
		.init_var_flags = (
			has_init_vars ? PyList_AsTuple(parameters->init_var_flags) :
			PyTuple_New(0)
		),
		.init_var_names = init_var_name_list != NULL ? PyList_AsTuple(init_var_name_list) : NULL,
		.init_var_annotations = kind_filtered_tuple(
			parameters->annotations,
			parameters->init_var_flags,
			true,
			has_init_vars
		),
	};

	if (
		all_names == NULL ||
		plan.annotations == NULL ||
		plan.metadata == NULL ||
		plan.init_var_flags == NULL ||
		plan.init_var_names == NULL ||
		plan.init_var_annotations == NULL
	) {
		field_plan_clear(&plan);

		return plan;
	}

	plan.all_names = py_move(&all_names);
	plan.new_names = Py_NewRef(new_names);

	return plan;
}

static PyObject * kind_filtered_tuple(
	PyObject * const values,
	PyObject * const init_var_flags,
	bool const init_vars,
	bool const has_init_vars
) {
	PY_OWNED(kept, kind_filtered(values, init_var_flags, init_vars, has_init_vars));

	return kept != NULL ? PyList_AsTuple(kept) : NULL;
}

static PyObject * kind_filtered(
	PyObject * const values,
	PyObject * const init_var_flags,
	bool const init_vars,
	bool const has_init_vars
) {
	if (!has_init_vars) {
		return init_vars ? PyList_New(0) : Py_NewRef(values);
	}

	PY_MOVABLE(kept, PyList_New(0));

	if (kept == NULL) {
		return NULL;
	}

	for (Py_ssize_t i = 0; i < PyList_GET_SIZE(values); i += 1) {
		if (
			(PyList_GET_ITEM(init_var_flags, i) == Py_True) == init_vars &&
			PyList_Append(kept, PyList_GET_ITEM(values, i)) < 0
		) {
			return NULL;
		}
	}

	return py_move(&kept);
}

static PyObject * without_removed(PyObject * const values, PyObject * const init_var_flags) {
	PY_MOVABLE(kept, PyList_New(0));

	if (kept == NULL) {
		return NULL;
	}

	for (Py_ssize_t i = 0; i < PyList_GET_SIZE(values); i += 1) {
		if (
			PyList_GET_ITEM(init_var_flags, i) != Py_None &&
			PyList_Append(kept, PyList_GET_ITEM(values, i)) < 0
		) {
			return NULL;
		}
	}

	return py_move(&kept);
}

static PyObject * class_var_positions_of(
	struct parameter_lists const * const parameters,
	PyObject * const default_by_name
) {
	PY_OWNED(positions, PyList_New(0));

	if (positions == NULL) {
		return NULL;
	}

	for (Py_ssize_t i = 0; i < PyList_GET_SIZE(parameters->init_var_flags); i += 1) {
		if (PyList_GET_ITEM(parameters->init_var_flags, i) != Py_None) {
			continue;
		}

		PyObject * const class_var_name = PyList_GET_ITEM(parameters->names, i);
		PY_OWNED(position, PyLong_FromSsize_t(i));
		PY_OWNED(value, dict_value_ref(default_by_name, class_var_name));

		if (value == NULL && !PyErr_Occurred()) {
			PyErr_Format(
				PyExc_SystemError,
				"salix internal error: ClassVar '%U' has no recorded value",
				class_var_name
			);
		}

		PY_OWNED(
			entry,
			position != NULL && value != NULL ? PyTuple_Pack(3, position, class_var_name, value) :
			NULL
		);

		if (entry == NULL || PyList_Append(positions, entry) < 0) {
			return NULL;
		}
	}

	return PyList_AsTuple(positions);
}
