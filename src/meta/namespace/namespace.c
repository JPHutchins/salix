#include <Python.h>
#include <stdbool.h>
#include <stddef.h>

#include "../meta.h"
#include "../../fields.h"
#include "../../mixin.h"
#include "../../options.h"
#include "../../owned.h"
#include "../../result.h"
#include "../../types.h"
#include "namespace.h"

static enum result set_match_args(
	PyObject * namespace,
	struct field_plan const * plan,
	bool wanted
);
static enum result unwrap_field_specifiers(PyObject * namespace, struct field_plan const * plan);
static enum result apply_options(
	PyObject * namespace,
	struct options options,
	struct options inherited,
	bool frozen_across_bases,
	bool bases_divert_setattro,
	bool body_defines_eq,
	bool inherits_body_eq,
	bool derive_not_equal
);
static enum result rebind(PyObject * namespace, char const * const * names, bool from_mixin);
static enum result drop_class_variables(PyObject * namespace, PyObject * all_names);
static enum result drop_none_signature(PyObject * namespace);

PyObject * build_class_namespace(
	PyObject * const original_namespace,
	struct field_plan const * const plan,
	struct options const options,
	StructType const * const base,
	bool const adds_weakref_slot,
	struct options const inherited,
	bool const frozen_across_bases,
	bool const bases_divert_setattro,
	bool const body_defines_eq,
	bool const inherits_body_eq,
	bool const derive_not_equal
) {
	PY_OWNED(slots, build_slots(plan->new_names, adds_weakref_slot));
	PY_MOVABLE(namespace, dict_copy(original_namespace));

	if (
		slots != NULL &&
		namespace != NULL &&
		drop_class_variables(namespace, plan->all_names) == RESULT_OK &&
		unwrap_field_specifiers(namespace, plan) == RESULT_OK &&
		drop_none_signature(namespace) == RESULT_OK &&
		PyDict_SetItemString(namespace, "__slots__", slots) == 0 &&
		set_match_args(namespace, plan, options.match_args) == RESULT_OK &&
		(
			apply_options(
				namespace,
				options,
				inherited,
				frozen_across_bases,
				bases_divert_setattro,
				body_defines_eq,
				inherits_body_eq,
				derive_not_equal
			) == RESULT_OK
		)
	) {
		return py_move(&namespace);
	}

	return NULL;
}

static enum result set_match_args(
	PyObject * const namespace,
	struct field_plan const * const plan,
	bool const wanted
) {
	if (!wanted) {
		return RESULT_OK;
	}

	return (
		PyDict_SetItemString(
			namespace,
			"__match_args__",
			plan->positional_names
		) == 0 ? RESULT_OK :
		RESULT_ERROR
	);
}

struct binding_plan binding_plan(
	struct options const options,
	struct options const inherited,
	bool const frozen_across_bases,
	bool const bases_divert_setattro,
	bool const body_defines_eq,
	bool const inherits_body_eq,
	bool const derive_not_equal,
	bool const body_defines_hash,
	bool const body_defines_setattr
) {
	struct binding_plan plan = {
		.answered_by_body = body_defines_eq || derive_not_equal,
		.rebind_comparison = options.eq != inherited.eq,
		.rebind_not_equal = options.eq != inherited.eq && !(body_defines_eq || derive_not_equal),
		.rebind_representation = options.repr != inherited.repr,
		.rebind_mutability = (
			options.frozen != inherited.frozen ||
			frozen_across_bases ||
			(options.frozen && bases_divert_setattro)
		),
		.match_args_wanted = options.match_args,
	};

	if (body_defines_hash) {
		plan.hash = HASH_BODY_DEFINED;
	} else if (inherits_body_eq) {
		plan.hash = HASH_INHERITED_EQ;
	} else if (body_defines_eq || (options.eq && (!options.frozen || body_defines_setattr))) {
		plan.hash = HASH_NONE;
	} else {
		plan.hash = HASH_BIND;
	}

	return plan;
}

static enum result apply_options(
	PyObject * const namespace,
	struct options const options,
	struct options const inherited,
	bool const frozen_across_bases,
	bool const bases_divert_setattro,
	bool const body_defines_eq,
	bool const inherits_body_eq,
	bool const derive_not_equal
) {
	int const defines_hash = dict_has_string(namespace, "__hash__");
	int const defines_setattr = dict_has_string(namespace, "__setattr__");

	if (defines_hash < 0 || defines_setattr < 0) {
		return RESULT_ERROR;
	}

	struct binding_plan const plan = binding_plan(
		options,
		inherited,
		frozen_across_bases,
		bases_divert_setattro,
		body_defines_eq,
		inherits_body_eq,
		derive_not_equal,
		defines_hash == 1,
		defines_setattr == 1
	);

	if (plan.answered_by_body) {
		int const defines_ne = dict_has_string(namespace, "__ne__");

		if (defines_ne < 0) {
			return RESULT_ERROR;
		}

		if (defines_ne == 0 && rebind(namespace, rebind_not_equal, false) != RESULT_OK) {
			return RESULT_ERROR;
		}
	}

	if (plan.rebind_comparison && rebind(namespace, rebind_comparison, options.eq) != RESULT_OK) {
		return RESULT_ERROR;
	}

	if (plan.rebind_not_equal && rebind(namespace, rebind_not_equal, options.eq) != RESULT_OK) {
		return RESULT_ERROR;
	}

	if (
		plan.rebind_representation &&
		rebind(namespace, rebind_representation, options.repr) != RESULT_OK
	) {
		return RESULT_ERROR;
	}

	if (
		plan.rebind_mutability &&
		rebind(namespace, rebind_mutability, options.frozen) != RESULT_OK
	) {
		return RESULT_ERROR;
	}

	switch (plan.hash) {
		case HASH_BODY_DEFINED:
		case HASH_INHERITED_EQ:
			break;
		case HASH_NONE:
			if (PyDict_SetItemString(namespace, "__hash__", Py_None) != 0) {
				return RESULT_ERROR;
			}

			break;
		case HASH_BIND:
			if (rebind(namespace, rebind_hash, options.eq) != RESULT_OK) {
				return RESULT_ERROR;
			}

			break;
	}

	return RESULT_OK;
}

static enum result rebind(
	PyObject * const namespace,
	char const * const * const names,
	bool const from_mixin
) {
	PyObject * const source = (
		from_mixin ? (PyObject *) &StructMixin_Type :
		(PyObject *) &PyBaseObject_Type
	);

	for (char const * const * name = names; *name != NULL; ++name) {
		int const present = dict_has_string(namespace, *name);

		if (present < 0) {
			return RESULT_ERROR;
		}

		if (present == 1) {
			continue;
		}

		PY_OWNED(bound, PyObject_GetAttrString(source, *name));

		if (bound == NULL || PyDict_SetItemString(namespace, *name, bound) < 0) {
			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

static enum result drop_class_variables(PyObject * const namespace, PyObject * const all_names) {
	for (Py_ssize_t i = 0; i < PyList_GET_SIZE(all_names); ++i) {
		PyObject * const field_name = PyList_GET_ITEM(all_names, i);
		int const present = PyDict_Contains(namespace, field_name);

		if (present < 0 || (present == 1 && PyDict_DelItem(namespace, field_name) < 0)) {
			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

static bool binds_a_field_specifier(PyObject * const namespace) {
	Py_ssize_t position = 0;
	PyObject * name;
	PyObject * value;

	while (PyDict_Next(namespace, &position, &name, &value)) {
		if (field_specifier_of(value).tag == FIELD_SPECIFIER_PRESENT) {
			return true;
		}
	}

	return false;
}

static enum result unwrap_field_specifiers(
	PyObject * const namespace,
	struct field_plan const * const plan
) {
	if (!binds_a_field_specifier(namespace)) {
		return RESULT_OK;
	}

	PY_OWNED(names, PyDict_Keys(namespace));

	if (names == NULL) {
		return RESULT_ERROR;
	}

	for (Py_ssize_t i = 0; i < PyList_GET_SIZE(names); i += 1) {
		PyObject * const name = PyList_GET_ITEM(names, i);
		PY_OWNED(bound, dict_value_ref(namespace, name));

		if (bound == NULL && PyErr_Occurred()) {
			return RESULT_ERROR;
		}

		struct field_specifier const specifier = field_specifier_of(bound);

		if (specifier.tag == FIELD_SPECIFIER_ABSENT) {
			continue;
		}

		int const parameter = PySequence_Contains(plan->parameter_names, name);
		int const annotated = (
			parameter != 0 ? parameter :
			PyDict_Contains(plan->declared_annotations, name)
		);

		if (annotated < 0) {
			return RESULT_ERROR;
		}

		if (annotated == 0) {
			PyErr_Format(
				PyExc_TypeError,
				(
					PyUnicode_Check(name) ?
					"'%U' is bound to field(), so it needs an annotation that makes it a field" :
					"%R is bound to field(), so it needs an annotation that makes it a field"
				),
				name
			);

			return RESULT_ERROR;
		}

		if (
			parameter == 1 &&
			(
				specifier.default_value != NULL ? PyDict_SetItem(
					namespace,
					name,
					specifier.default_value
				) < 0 :
				PyDict_DelItem(namespace, name) < 0
			)
		) {
			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

static enum result drop_none_signature(PyObject * const namespace) {
	PyObject * const bound = dict_get_string(namespace, "__signature__");

	if (bound == NULL) {
		return PyErr_Occurred() ? RESULT_ERROR : RESULT_OK;
	}

	if (bound != Py_None) {
		return RESULT_OK;
	}

	return PyDict_DelItemString(namespace, "__signature__") < 0 ? RESULT_ERROR : RESULT_OK;
}
