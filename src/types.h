#pragma once

#include <Python.h>
#include <stdbool.h>
#include <stddef.h>

#include "meta.h"
#include "options.h"
#include "owned.h"
#include "result.h"

#if PY_VERSION_HEX < 0x030C0000
#	include <structmember.h>

enum {
	SLOT_MEMBER_TYPE = T_OBJECT_EX,
	OBJECT_MEMBER = T_OBJECT,
	SIZE_MEMBER = T_PYSSIZET,
	READ_ONLY_MEMBER = READONLY,
};
#else
enum {
	SLOT_MEMBER_TYPE = Py_T_OBJECT_EX,
	OBJECT_MEMBER = _Py_T_OBJECT,
	SIZE_MEMBER = Py_T_PYSSIZET,
	READ_ONLY_MEMBER = Py_READONLY,
};
#endif

enum parameter_kind : unsigned char {
	PARAMETER_FIELD,
	PARAMETER_INIT_VAR,
};

struct parameter_shape {
	enum parameter_kind kind;
	bool keyword_only;
};

static inline struct parameter_shape parameter_shape_at(
	struct parameter_shape const * const shapes,
	Py_ssize_t const position
) {
	return (
		shapes != NULL ? shapes[position] :
		(struct parameter_shape){.kind = PARAMETER_FIELD, .keyword_only = false}
	);
}

typedef struct StructType {
	PyHeapTypeObject heap_type;
	struct salix_state * struct_state;

	PyObject * struct_field_names;
	PyObject * struct_defaults;
	PyObject * struct_annotations;
	PyObject * struct_metadata;
	Py_ssize_t * struct_slot_offsets;
	Py_ssize_t * struct_member_offsets;
	PyObject * struct_post_init;
	PyObject * struct_singleton;
	PyObject * struct_signature;
	PyObject * struct_field_records;
	PyObject * struct_init_var_names;
	PyObject * struct_init_var_defaults;
	PyObject * struct_init_var_annotations;
	PyObject * struct_declared_names;
	PyObject * struct_class_var_positions;
	struct parameter_shape * struct_parameter_shapes;
	Py_ssize_t * struct_field_default_indices;
	Py_ssize_t * struct_init_var_default_indices;

	Py_ssize_t struct_field_count;
	Py_ssize_t struct_member_count;
	Py_ssize_t struct_init_var_count;
	Py_ssize_t struct_positional_count;
	struct options struct_options;

	bool struct_resolves_body_eq;
	bool struct_author_new;
	bool struct_family_owned;
	bool struct_group_family;
	bool struct_own_init;
	bool struct_cannot_create;
	int struct_creation_stage;
	unsigned long struct_builder_thread;
	bool struct_copies_through_reduce;
	initproc struct_installed_init;
	Py_ssize_t struct_message_index;
	Py_ssize_t struct_exceptions_index;
} StructType;

#if PY_VERSION_HEX >= 0x030B0000
struct group_layout_with_excs_str {
	PyException_HEAD
	PyObject * msg;
	PyObject * excs;
	PyObject * excs_str;
};

static_assert(
	offsetof(PyBaseExceptionGroupObject, excs) == offsetof(struct group_layout_with_excs_str, excs)
);
static_assert(
	sizeof(PyBaseExceptionGroupObject) == offsetof(struct group_layout_with_excs_str, excs_str) ||
	sizeof(PyBaseExceptionGroupObject) == sizeof(struct group_layout_with_excs_str)
);
#endif

static inline bool group_layout_has_excs_str(void) {
#if PY_VERSION_HEX >= 0x030B0000
	return ((PyTypeObject *) PyExc_BaseExceptionGroup)->tp_basicsize ==
		(Py_ssize_t) sizeof(struct group_layout_with_excs_str);
#endif

	return false;
}

static inline PyObject * * group_excs_str_slot(PyObject * const group) {
#if PY_VERSION_HEX >= 0x030B0000
	if (group_layout_has_excs_str()) {
		return &((struct group_layout_with_excs_str *) group)->excs_str;
	}
#endif

	return NULL;
}

static inline PyObject * group_excs_str(PyObject * const source) {
	PyObject * * const slot = group_excs_str_slot(source);

	return slot != NULL ? *slot : NULL;
}

static inline bool is_exception_struct(PyTypeObject * const cls) {
	return (
		PyType_FastSubclass(cls, Py_TPFLAGS_BASE_EXC_SUBCLASS) &&
		PyType_FastSubclass(cls->tp_base, Py_TPFLAGS_BASE_EXC_SUBCLASS)
	);
}

static inline bool runs_an_author_new(PyTypeObject const * const cls) {
	PyTypeObject const * built_in = cls;

	while ((built_in->tp_flags & Py_TPFLAGS_HEAPTYPE) != 0) {
		built_in = built_in->tp_base;
	}

	return cls->tp_new != built_in->tp_new;
}

static inline bool is_struct_class(PyObject * const object) {
	return PyObject_TypeCheck(object, &StructMeta_Type);
}

static inline bool is_struct(PyObject * const self) {
	return is_struct_class((PyObject *) Py_TYPE(self));
}

static inline StructType * struct_type_of(PyObject * const self) {
	return (StructType *) Py_TYPE(self);
}

static inline bool struct_has_type(PyObject * const self, StructType const * const type) {
	return struct_type_of(self) == type;
}

static inline enum result struct_kept_class(StructType const * const type, PyObject * const self) {
	if (struct_has_type(self, type)) {
		return RESULT_OK;
	}

	PyErr_SetString(PyExc_RuntimeError, "the class of a struct changed while it was read");

	return RESULT_ERROR;
}

static inline char const * struct_type_name(StructType const * const type) {
	return type->heap_type.ht_type.tp_name;
}

#if PY_VERSION_HEX < 0x030B0000
static inline PyObject * struct_type_qualname(StructType * const type) {
	return Py_NewRef(type->heap_type.ht_qualname);
}
#else
static inline PyObject * struct_type_qualname(StructType * const type) {
	return PyType_GetQualName(&type->heap_type.ht_type);
}
#endif

static inline PyObject * * struct_slot(
	StructType const * const type,
	PyObject * const self,
	Py_ssize_t const index
) {
	return (PyObject * *) ((char *) self + type->struct_slot_offsets[index]);
}

#if PY_VERSION_HEX < 0x030C0000
static inline PyObject * struct_type_dict(PyTypeObject * const type) {
	return Py_XNewRef(type->tp_dict);
}
#else
static inline PyObject * struct_type_dict(PyTypeObject * const type) {
	return PyType_GetDict(type);
}
#endif

static inline PyObject * type_lookup_ref(PyTypeObject * const type, PyObject * const name) {
#if PY_VERSION_HEX >= 0x030D0000
	return _PyType_LookupRef(type, name);
#else
	return Py_XNewRef(_PyType_Lookup(type, name));
#endif
}

static inline PyObject * dict_value_ref(PyObject * const mapping, PyObject * const key) {
#if PY_VERSION_HEX >= 0x030D0000
	PyObject * value = NULL;

	return PyDict_GetItemRef(mapping, key, &value) < 0 ? NULL : value;
#else
	PyObject * const value = PyDict_GetItemWithError(mapping, key);

	return value != NULL ? Py_XNewRef(value) : NULL;
#endif
}

static inline PyObject * dict_get_string(PyObject * const mapping, char const * const name) {
	PyObject * const key = PyUnicode_FromString(name);

	if (key == NULL) {
		return NULL;
	}

	PyObject * const value = PyDict_GetItemWithError(mapping, key);
	Py_DECREF(key);

	return value;
}

static inline int dict_has_string(PyObject * const mapping, char const * const name) {
	PyObject * const value = dict_get_string(mapping, name);

	if (value != NULL) {
		return 1;
	}

	return PyErr_Occurred() ? -1 : 0;
}

#if PY_VERSION_HEX < 0x030D0000
#	define STRUCT_BEGIN_CRITICAL_SECTION(object) {
#	define STRUCT_END_CRITICAL_SECTION() }
#	define STRUCT_BEGIN_CRITICAL_SECTION2(first, second) {
#	define STRUCT_END_CRITICAL_SECTION2() }
#else
#	define STRUCT_BEGIN_CRITICAL_SECTION(object) Py_BEGIN_CRITICAL_SECTION(object)
#	define STRUCT_END_CRITICAL_SECTION() Py_END_CRITICAL_SECTION()
#	define STRUCT_BEGIN_CRITICAL_SECTION2(first, second) Py_BEGIN_CRITICAL_SECTION2(first, second)
#	define STRUCT_END_CRITICAL_SECTION2() Py_END_CRITICAL_SECTION2()
#endif

struct slot_pair {
	PyObject * mine;
	PyObject * theirs;
};

static inline PyObject * locked_read(PyObject * const owner, PyObject * const * const place) {
	PyObject * value;

	STRUCT_BEGIN_CRITICAL_SECTION(owner);
	value = Py_XNewRef(*place);
	STRUCT_END_CRITICAL_SECTION();

	return value;
}

static inline void locked_replace(
	PyObject * const owner,
	PyObject * * const place,
	PyObject * const value
) {
	PyObject * replaced;

	STRUCT_BEGIN_CRITICAL_SECTION(owner);
	replaced = *place;
	*place = value;
	STRUCT_END_CRITICAL_SECTION();

	Py_XDECREF(replaced);
}

static inline void locked_fill(
	PyObject * const owner,
	PyObject * * const place,
	PyObject * const value
) {
	PyObject * unused = value;

	STRUCT_BEGIN_CRITICAL_SECTION(owner);

	if (*place == NULL) {
		*place = py_move(&unused);
	}

	STRUCT_END_CRITICAL_SECTION();

	Py_XDECREF(unused);
}

static inline PyObject * struct_slot_ref(
	StructType const * const type,
	PyObject * const self,
	Py_ssize_t const index
) {
	return locked_read(self, struct_slot(type, self, index));
}

static inline struct slot_pair struct_differing_pair_ref_from(
	StructType const * const type,
	PyObject * const self,
	PyObject * const other,
	Py_ssize_t * const index
) {
	PyObject * mine;
	PyObject * theirs;

	STRUCT_BEGIN_CRITICAL_SECTION2(self, other);
	mine = *struct_slot(type, self, * index);
	theirs = *struct_slot(type, other, * index);

	while (mine == theirs && *index + 1 < type->struct_field_count) {
		*index += 1;
		mine = *struct_slot(type, self, * index);
		theirs = *struct_slot(type, other, * index);
	}

	if (mine == theirs) {
		mine = NULL;
		theirs = NULL;
	} else {
		mine = Py_NewRef(mine != NULL ? mine : Py_None);
		theirs = Py_NewRef(theirs != NULL ? theirs : Py_None);
	}

	STRUCT_END_CRITICAL_SECTION2();

	return (struct slot_pair){.mine = mine, .theirs = theirs};
}

static inline void struct_slots_ref_into(
	StructType const * const type,
	PyObject * const self,
	PyObject * * const values,
	PyObject * const missing
) {
	STRUCT_BEGIN_CRITICAL_SECTION(self);

	for (Py_ssize_t i = 0; i < type->struct_field_count; ++i) {
		PyObject * const value = *struct_slot(type, self, i);

		values[i] = value != NULL ? Py_NewRef(value) : Py_XNewRef(missing);
	}

	STRUCT_END_CRITICAL_SECTION();
}

static inline PyObject * struct_slots_by_name(
	StructType const * const type,
	PyObject * const self
) {
	PyObject * by_name = NULL;

	STRUCT_BEGIN_CRITICAL_SECTION(self);

	Py_ssize_t set_count = 0;

	for (Py_ssize_t i = 0; i < type->struct_field_count; ++i) {
		set_count += *struct_slot(type, self, i) != NULL;
	}

	by_name = _PyDict_NewPresized(set_count);

	for (Py_ssize_t i = 0; by_name != NULL && i < type->struct_field_count; ++i) {
		PyObject * const value = *struct_slot(type, self, i);

		if (
			value != NULL &&
			PyDict_SetItem(by_name, PyTuple_GET_ITEM(type->struct_field_names, i), value) < 0
		) {
			Py_CLEAR(by_name);
		}
	}

	STRUCT_END_CRITICAL_SECTION();

	return by_name;
}

[[gnu::always_inline]] static inline void struct_slots_copy_unlocked(
	StructType const * const type,
	PyObject * const source,
	PyObject * const destination,
	PyObject * * const dict
) {
	for (Py_ssize_t i = 0; i < type->struct_field_count; ++i) {
		PyObject * const value = *struct_slot(type, source, i);
		PyObject * * const destination_slot = struct_slot(type, destination, i);

		if (value != NULL && *destination_slot == NULL) {
			*destination_slot = Py_NewRef(value);
		}
	}

	for (Py_ssize_t i = 0; i < type->struct_member_count; ++i) {
		Py_ssize_t const offset = type->struct_member_offsets[i];
		PyObject * const value = *(PyObject * *) ((char *) source + offset);
		PyObject * * const destination_slot = (PyObject * *) ((char *) destination + offset);

		if (value != NULL && *destination_slot == NULL) {
			*destination_slot = Py_NewRef(value);
		}
	}

	PyObject * * const dict_slot = _PyObject_GetDictPtr(source);

	if (dict_slot != NULL) {
		*dict = Py_XNewRef(*dict_slot);
	}
}

static inline void struct_slots_copy_into(
	StructType const * const type,
	PyObject * const source,
	PyObject * const destination,
	PyObject * * const dict
) {
	STRUCT_BEGIN_CRITICAL_SECTION(source);
	struct_slots_copy_unlocked(type, source, destination, dict);
	STRUCT_END_CRITICAL_SECTION();
}

static inline void struct_slots_copy_into_shared(
	StructType const * const type,
	PyObject * const source,
	PyObject * const destination,
	PyObject * * const dict
) {
	STRUCT_BEGIN_CRITICAL_SECTION2(source, destination);
	struct_slots_copy_unlocked(type, source, destination, dict);
	STRUCT_END_CRITICAL_SECTION2();
}

[[gnu::always_inline]] static inline int struct_dict_merged(
	PyObject * const source_dict,
	PyObject * const destination,
	bool const shared
) {
	PyObject * const copied = dict_copy(source_dict);

	if (copied == NULL) {
		return -1;
	}

	PyObject * * const own_slot = _PyObject_GetDictPtr(destination);

	if (own_slot != NULL && *own_slot != NULL) {
		PyObject * const own = shared ? locked_read(destination, own_slot) : *own_slot;
		PY_OWNED(held, shared ? own : NULL);

		if (own != NULL && PyDict_Update(copied, own) < 0) {
			Py_DECREF(copied);

			return -1;
		}
	}

	int const installed = PyObject_GenericSetDict(destination, copied, NULL);
	Py_DECREF(copied);

	return installed;
}

static inline int struct_dict_copy_merged(
	PyObject * const source_dict,
	PyObject * const destination
) {
	return struct_dict_merged(source_dict, destination, false);
}

enum { NO_DEFAULT = -1 };

static inline PyObject * struct_field_default(
	StructType const * const type,
	Py_ssize_t const index
) {
	Py_ssize_t const default_index = type->struct_field_default_indices[index];

	return (
		default_index == NO_DEFAULT ? NULL :
		PyTuple_GET_ITEM(type->struct_defaults, default_index)
	);
}

static inline PyObject * struct_init_var_default(
	StructType const * const type,
	Py_ssize_t const index
) {
	Py_ssize_t const default_index = type->struct_init_var_default_indices[index];

	return (
		default_index == NO_DEFAULT ? NULL :
		PyTuple_GET_ITEM(type->struct_init_var_defaults, default_index)
	);
}

static inline Py_ssize_t struct_parameter_count(StructType const * const type) {
	return type->struct_field_count + type->struct_init_var_count;
}

static inline struct parameter_shape struct_parameter_shape(
	StructType const * const type,
	Py_ssize_t const position
) {
	return parameter_shape_at(type->struct_parameter_shapes, position);
}

static inline enum parameter_kind struct_parameter_kind(
	StructType const * const type,
	Py_ssize_t const position
) {
	return struct_parameter_shape(type, position).kind;
}

enum struct_creation_stage : int {
	STRUCT_BEING_CREATED,
	STRUCT_INSTALLED_FOR_ITS_BUILDER,
	STRUCT_CREATED,
	STRUCT_ABANDONED,
};

static inline enum struct_creation_stage struct_creation_stage_of(StructType const * const type) {
#if PY_VERSION_HEX >= 0x030D0000
	return _Py_atomic_load_int_acquire(&type->struct_creation_stage);
#else
	return type->struct_creation_stage;
#endif
}

static inline char const * unusable_reason(StructType const * const type) {
	char const * const unfinished = "until its class has finished being created";

	switch (struct_creation_stage_of(type)) {
		case STRUCT_BEING_CREATED:
			return unfinished;
		case STRUCT_INSTALLED_FOR_ITS_BUILDER: return (
			type->struct_builder_thread == PyThread_get_thread_ident() ? NULL :
			unfinished
		);
		case STRUCT_ABANDONED:
			return "because its class failed to build";
		case STRUCT_CREATED:
			break;
	}

	return NULL;
}

static inline void struct_class_advance_to(
	StructType * const type,
	enum struct_creation_stage const stage
) {
	if (stage <= struct_creation_stage_of(type)) {
		return;
	}

	if (stage == STRUCT_INSTALLED_FOR_ITS_BUILDER) {
		type->struct_builder_thread = PyThread_get_thread_ident();
	}

#if PY_VERSION_HEX >= 0x030D0000
	_Py_atomic_store_int_release(&type->struct_creation_stage, stage);
#else
	type->struct_creation_stage = stage;
#endif
}

static inline struct salix_state * created_struct_state_of(PyObject * const self) {
	return is_struct(self) ? struct_type_of(self)->struct_state : NULL;
}

static inline PyObject * dict_safe_to_read_unlocked(PyObject * const dict) {
#ifdef Py_GIL_DISABLED
	return PyDict_Copy(dict);
#else
	return Py_NewRef(dict);
#endif
}

static inline bool refused_until_created(
	StructType const * const type,
	char const * const operation
) {
	char const * const unusable = unusable_reason(type);

	if (unusable == NULL) {
		return false;
	}

	PyErr_Format(
		PyExc_TypeError,
		"cannot %s '%.200s' %s",
		operation,
		struct_type_name(type),
		unusable
	);

	return true;
}

static inline PyObject * struct_tuple_or_empty(PyObject * const tuple) {
	return tuple != NULL ? Py_NewRef(tuple) : PyTuple_New(0);
}

enum struct_metadata : int {
	STRUCT_FIELD_NAMES,
	STRUCT_DEFAULTS,
	STRUCT_ANNOTATIONS,
	STRUCT_METADATA,
};

static inline PyObject * struct_metadata(
	StructType const * const type,
	enum struct_metadata const which
) {
	char const * const unusable = unusable_reason(type);

	if (unusable != NULL) {
		PyErr_Format(
			PyExc_AttributeError,
			"the fields of '%.200s' cannot be read %s",
			struct_type_name(type),
			unusable
		);

		return NULL;
	}

	switch (which) {
		case STRUCT_FIELD_NAMES:
			return struct_tuple_or_empty(type->struct_field_names);
		case STRUCT_DEFAULTS:
			return struct_tuple_or_empty(type->struct_defaults);
		case STRUCT_ANNOTATIONS:
			return struct_tuple_or_empty(type->struct_annotations);
		case STRUCT_METADATA:
			return struct_tuple_or_empty(type->struct_metadata);
	}

	Py_UNREACHABLE();
}

static inline PyMemberDef * struct_heap_type_members(StructType * const type) {
	return (PyMemberDef *) ((char *) type + Py_TYPE(type)->tp_basicsize);
}
