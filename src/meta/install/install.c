#include <Python.h>
#include <stdbool.h>

#include "../../construct.h"
#include "../../construct/construct.h"
#include "../../fields.h"
#include "../meta.h"
#include "../../mixin/mixin.h"
#include "../../options.h"
#include "../../owned.h"
#include "../../result.h"
#include "../../types.h"
#include "install.h"

void install_parameters(StructType * const struct_class, struct field_plan * const plan) {
	PyObject * const replaced_tables[] = {
		struct_class->struct_defaults,
		struct_class->struct_annotations,
		struct_class->struct_metadata,
		struct_class->struct_init_var_names,
		struct_class->struct_init_var_defaults,
		struct_class->struct_init_var_annotations,
		struct_class->struct_declared_names,
		struct_class->struct_class_var_positions,
		struct_class->struct_field_records,
		struct_class->struct_signature,
	};
	void * const replaced_arrays[] = {
		struct_class->struct_field_default_indices,
		struct_class->struct_init_var_default_indices,
		struct_class->struct_parameter_shapes,
	};

	struct_class->struct_defaults = Py_NewRef(plan->defaults);
	struct_class->struct_field_default_indices = plan->field_default_indices;
	struct_class->struct_annotations = Py_NewRef(plan->annotations);
	struct_class->struct_metadata = Py_NewRef(plan->metadata);
	struct_class->struct_init_var_names = Py_NewRef(plan->init_var_names);
	struct_class->struct_init_var_defaults = Py_NewRef(plan->init_var_defaults);
	struct_class->struct_init_var_default_indices = plan->init_var_default_indices;
	struct_class->struct_init_var_annotations = Py_NewRef(plan->init_var_annotations);
	struct_class->struct_declared_names = Py_NewRef(plan->declared_names);
	struct_class->struct_class_var_positions = Py_XNewRef(plan->class_var_positions);
	struct_class->struct_parameter_shapes = plan->parameter_shapes;
	struct_class->struct_positional_count = plan->positional_count;
	struct_class->struct_init_var_count = PyTuple_GET_SIZE(plan->init_var_names);
	struct_class->struct_field_records = NULL;
	struct_class->struct_signature = NULL;
	plan->field_default_indices = NULL;
	plan->init_var_default_indices = NULL;
	plan->parameter_shapes = NULL;

	for (size_t i = 0; i < Py_ARRAY_LENGTH(replaced_arrays); i += 1) {
		PyMem_Free(replaced_arrays[i]);
	}

	for (size_t i = 0; i < Py_ARRAY_LENGTH(replaced_tables); i += 1) {
		Py_XDECREF(replaced_tables[i]);
	}
}

enum result install_fields(
	StructType * const struct_class,
	StructType const * const base,
	struct field_plan * const plan,
	struct options const options,
	bool const resolves_body_eq
) {
	PY_MOVABLE(field_names, PyList_AsTuple(plan->all_names));

	if (field_names == NULL) {
		return RESULT_ERROR;
	}

	Py_ssize_t const field_count = PyTuple_GET_SIZE(field_names);

	for (Py_ssize_t i = 0; i < field_count; i += 1) {
		PyUnicode_InternInPlace(&PyTuple_GET_ITEM(field_names, i));
	}

	if (hash_names(field_names) != RESULT_OK || hash_names(plan->init_var_names) != RESULT_OK) {
		return RESULT_ERROR;
	}

	Py_ssize_t * const offsets =
		resolve_slot_offsets(struct_class, base, field_names, plan->new_names);

	if (offsets == NULL) {
		return RESULT_ERROR;
	}

	Py_ssize_t member_count = 0;
	Py_ssize_t * const member_offsets =
		resolve_member_offsets(struct_class, offsets, field_count, &member_count);

	if (member_offsets == NULL) {
		PyMem_Free(offsets);

		return RESULT_ERROR;
	}

	STRUCT_BEGIN_CRITICAL_SECTION(struct_class);
	install_parameters(struct_class, plan);
	struct_class->struct_field_names = py_move(&field_names);
	struct_class->struct_slot_offsets = offsets;
	struct_class->struct_member_offsets = member_offsets;
	struct_class->struct_member_count = member_count;
	struct_class->struct_field_count = field_count;
	struct_class->struct_options = options;
	struct_class->struct_resolves_body_eq = resolves_body_eq;
	STRUCT_END_CRITICAL_SECTION();

	return RESULT_OK;
}

static bool author_new_in_chain(PyTypeObject * const cls) {
	PY_MOVABLE(held, NULL);

	for (PyTypeObject * entry = cls; entry != NULL; entry = entry->tp_base) {
		if ((entry->tp_flags & Py_TPFLAGS_HEAPTYPE) == 0) {
			break;
		}

		Py_XSETREF(held, Py_NewRef((PyObject *) entry));

		int const present = dict_has_string(entry->tp_dict, "__new__");

		if (present < 0) {
			PyErr_Clear();

			return false;
		}

		if (present != 0) {
			return true;
		}
	}

	return false;
}

static int an_author_sets_the_fields(
	struct constructing const constructing,
	PyObject * const mro,
	struct new_definer const definer
) {
	return (
		(
			definer.tag == NEW_DEFINER_ALLOCATOR ||
			extends_a_struct_left_to_an_author(constructing, mro)
		) ? runs_an_author_init(constructing, mro) :
		0
	);
}

static struct field_lookup field_named(
	StructType const * const struct_class,
	char const * const name
) {
	if (struct_class->struct_field_names == NULL) {
		return (struct field_lookup){.tag = FIELD_LOOKUP_MISSING};
	}

	PY_OWNED(name_object, PyUnicode_FromString(name));

	return (
		name_object != NULL ? find_field(struct_class, name_object) :
		(struct field_lookup){.tag = FIELD_LOOKUP_ERROR}
	);
}

enum result install_constructor(StructType * const struct_class, PyObject * const namespace) {
	PY_OWNED(mro, Py_NewRef(struct_class->heap_type.ht_type.tp_mro));
	bool const own_init = defines_own_init(struct_class, mro, namespace);
	struct_class->struct_own_init = own_init;

	__attribute__((cleanup(new_definer_clear))) struct new_definer const definer = nearest_new(
		&struct_class->heap_type.ht_type,
		mro
	);

	if (refuse_a_skipped_new(struct_class, definer, own_init) != RESULT_OK) {
		return RESULT_ERROR;
	}

	struct constructing const constructing = constructing_type(
		&struct_class->heap_type.ht_type,
		mro
	);

	bool const drops_parameters = init_drops_parameters(struct_class, constructing.type);
	int const authored = (
		drops_parameters ? an_author_sets_the_fields(constructing, mro, definer) :
		0
	);

	if (authored < 0) {
		return RESULT_ERROR;
	}

	struct_class->struct_family_owned = constructing.exception_family && authored == 0;

	if (
		drops_parameters &&
		authored == 0 &&
		refuse_dropped_parameters(struct_class, constructing.type, definer) != RESULT_OK
	) {
		return RESULT_ERROR;
	}

	bool const cannot_create = (
		definer.tag == NEW_DEFINER_NONE ||
		(
			struct_class->heap_type.ht_type.tp_new == NULL &&
			struct_class->heap_type.ht_type.tp_base->tp_basicsize > PyBaseObject_Type.tp_basicsize
		)
	);

	struct_class->struct_cannot_create = cannot_create;

	int const through_reduce = copies_through_reduce(struct_class);

	if (through_reduce < 0) {
		return RESULT_ERROR;
	}

	struct_class->struct_copies_through_reduce = through_reduce == 1;

	if (own_init) {
		initproc captured_init = (
			struct_class->struct_installed_init != NULL ? struct_class->struct_installed_init :
			struct_class->heap_type.ht_type.tp_init
		);

		for (
			PyTypeObject * chain = struct_class->heap_type.ht_type.tp_base;
			(
				captured_init == Struct_init_wrapper &&
				chain != NULL &&
				is_struct_class((PyObject *) chain)
			);
			chain = chain->tp_base
		) {
			captured_init = ((StructType *) chain)->struct_installed_init;
		}

		struct_class->struct_installed_init = captured_init;
		struct_class->heap_type.ht_type.tp_init = Struct_init_wrapper;
	} else if (!cannot_create && struct_class->heap_type.ht_type.tp_new == NULL) {
		struct_class->heap_type.ht_type.tp_new = PyBaseObject_Type.tp_new;
	}

	struct_class->struct_author_new = author_new_in_chain(&struct_class->heap_type.ht_type);
	struct_class->struct_group_family = group_family_in_mro(&struct_class->heap_type.ht_type);

	struct field_lookup const message = field_named(struct_class, "message");
	struct field_lookup const exceptions = field_named(struct_class, "exceptions");

	if (message.tag == FIELD_LOOKUP_ERROR || exceptions.tag == FIELD_LOOKUP_ERROR) {
		return RESULT_ERROR;
	}

	struct_class->struct_message_index = message.tag == FIELD_LOOKUP_FOUND ? message.index : -1;
	struct_class->struct_exceptions_index = (
		exceptions.tag == FIELD_LOOKUP_FOUND ? exceptions.index :
		-1
	);

	return install_post_init(struct_class);
}

enum result ensure_singleton(
	StructType * const struct_class,
	PyObject * const namespace,
	bool const bases_divert_setattro
) {
	int const new_present = dict_has_string(namespace, "__new__");

	if (new_present < 0) {
		PyErr_Clear();
	}

	bool const qualifies = (
		struct_class->struct_options.frozen &&
		!struct_class->struct_options.weakref &&
		struct_class->struct_field_count == 0 &&
		struct_class->struct_init_var_count == 0 &&
		!struct_class->struct_own_init &&
		!struct_class->struct_cannot_create &&
		(
			struct_class->heap_type.ht_type.tp_new == NULL ||
			struct_class->heap_type.ht_type.tp_new == PyBaseObject_Type.tp_new
		) &&
		new_present == 0 &&
		collect_member_offsets(struct_class, NULL, 0, true, NULL) == 0 &&
		!bases_divert_setattro &&
		Py_TYPE(struct_class)->tp_call == StructMeta_Type.tp_call
	);

	if (!qualifies) {
		Py_CLEAR(struct_class->struct_singleton);

		return RESULT_OK;
	}

	if (struct_class->struct_singleton != NULL) {
		return RESULT_OK;
	}

	PY_MOVABLE(singleton, Struct_vectorcall((PyObject *) struct_class, NULL, 0, NULL));

	if (singleton == NULL) {
		return RESULT_ERROR;
	}

	if (Py_TYPE(singleton) != (PyTypeObject *) struct_class) {
		PyErr_SetString(
			PyExc_SystemError,
			"salix internal error: the singleton build returned a different type"
		);

		return RESULT_ERROR;
	}

	struct_class->struct_singleton = py_move(&singleton);

	return RESULT_OK;
}

enum result install_post_init(StructType * const struct_class) {
	PyObject * const hook = optional_attribute((PyObject *) struct_class, "__post_init__");

	if (hook == NULL && PyErr_Occurred()) {
		return RESULT_ERROR;
	}

	Py_XSETREF(struct_class->struct_post_init, hook);

	return RESULT_OK;
}
