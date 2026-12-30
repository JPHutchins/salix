#pragma once

#include <Python.h>
#include <stdatomic.h>
#include <stdbool.h>

#include "../options.h"
#include "../result.h"

typedef struct StructType StructType;
struct field_plan;

enum hash_binding {
	HASH_BODY_DEFINED,
	HASH_INHERITED_EQ,
	HASH_NONE,
	HASH_BIND,
};

struct binding_plan {
	bool answered_by_body;
	bool rebind_comparison;
	bool rebind_not_equal;
	bool rebind_representation;
	bool rebind_mutability;
	enum hash_binding hash;
	bool match_args_wanted;
};

extern PyTypeObject StructMeta_Type;

PyObject * StructMeta_new(PyTypeObject * metatype, PyObject * args, PyObject * keywords);

PyObject * struct_create_root(
	PyObject * name,
	PyObject * bases,
	PyObject * namespace,
	PyObject * module
);

struct member_lookup {
	enum { MEMBER_LOOKUP_FOUND, MEMBER_LOOKUP_MISSING, MEMBER_LOOKUP_ERROR } tag;
	Py_ssize_t slot_offset;
};

struct member_lookup find_member(
	struct PyMemberDef const * members,
	Py_ssize_t member_count,
	PyObject * name
);

struct class_entry {
	enum { CLASS_ENTRY_ERROR, CLASS_ENTRY_FREE, CLASS_ENTRY_FIELD, CLASS_ENTRY_CLASS_VAR } tag;
	PyTypeObject * owner;
	PyObject * value;
};

struct class_entry class_entry_of(PyTypeObject * type, PyObject * name);
void class_entry_clear(struct class_entry * entry);

struct equality_source {
	enum { EQUALITY_RESOLVED, EQUALITY_FAILED } tag;
	bool from_a_body;
	bool needs_derived_not_equal;
};

struct base_facts {
	bool fielded_frozen;
	bool weakref_carried;
	bool instance_dict_carried;
};

struct base_survey {
	StructType * behaviour;
	struct base_facts facts;
};

bool every_base_is_a_class(PyObject * bases);
StructType * find_struct_base(PyObject * bases);
StructType * find_behaviour_base(PyObject * bases);
struct equality_source resolves_body_equality(PyObject * bases);
struct base_survey survey_bases(PyObject * bases);
struct options inherited_options(StructType const * behaviour, struct base_facts facts);
bool any_struct_base_is_mutable(PyObject * bases);
enum { SETTLE_BINDING_COUNT = 7 };

#if defined(Py_GIL_DISABLED) && PY_VERSION_HEX >= 0x030E0000 && PY_VERSION_HEX < 0x030F0000
#	define SALIX_AVOIDS_THE_LOCK_OF_ATOMIC_TYPES
#endif

enum deepcopy_table {
	DEEPCOPY_FUNCTION,
#ifdef SALIX_AVOIDS_THE_LOCK_OF_ATOMIC_TYPES
	DEEPCOPY_ATOMIC_TYPE_COUNT,
#endif
	DEEPCOPY_DISPATCH,
	DEEPCOPY_ATOMIC_TYPES,
	DEEPCOPY_ATOMIC_COPIER,
	DEEPCOPY_LIST,
	DEEPCOPY_DICT,
	DEEPCOPY_REDUCTORS,
	DEEPCOPY_TABLE_COUNT,
};

enum pickle_cached {
	PICKLE_REDUCE_EX_NAME,
	PICKLE_REDUCE_NAME,
	PICKLE_SETSTATE_NAME,
	PICKLE_GETSTATE_NAME,
	PICKLE_SLOTNAMES_NAME,
	PICKLE_NEWOBJ_NAME,
	PICKLE_GETNEWARGS_NAME,
	PICKLE_GETNEWARGS_EX_NAME,
	PICKLE_OBJECT_REDUCE_EX,
	PICKLE_CACHED_COUNT,
};

enum copy_cached {
	COPY_SHALLOW_HOOK_NAME,
	COPY_DEEP_HOOK_NAME,
	COPY_DEEPCOPY_NAME,
	COPY_DISPATCH_TABLE_NAME,
	COPY_CACHED_COUNT,
};

struct salix_state {
	PyObject * mixin_bindings[SETTLE_BINDING_COUNT];
	PyObject * object_bindings[SETTLE_BINDING_COUNT];
	PyObject * pickle_cache[PICKLE_CACHED_COUNT];
	PyObject * copy_cache[COPY_CACHED_COUNT];
	_Atomic (PyObject *) copy_module;
	_Atomic (PyObject *) copy_dispatch_table;
	_Atomic (PyObject *) copy_deepcopy;
	int copy_watcher;
	PyObject * mixin_replace;
	PyObject * handoff_attempt;
	PyObject * handoff_declined;
	PyObject * handoff_new;
	PyObject * frozen_instance_error;
	PyObject * copyreg_module;
	_Atomic (PyObject *) deepcopy_tables;
	_Atomic (PyObject *) default_deepcopy;
	PyObject * missing;
	PyObject * empty_metadata;
};

bool any_base_diverts_setattro(PyObject * bases);
bool carries_weakref_slot(PyTypeObject const * type);

struct binding_plan binding_plan(
	struct options options,
	struct options inherited,
	bool frozen_across_bases,
	bool bases_divert_setattro,
	bool body_defines_eq,
	bool inherits_body_eq,
	bool derive_not_equal,
	bool body_defines_hash,
	bool body_defines_setattr
);

extern char const * const rebind_comparison[];
extern char const * const rebind_not_equal[];
extern char const * const rebind_representation[];
extern char const * const rebind_mutability[];
extern char const * const rebind_hash[];

PyObject * build_class_namespace(
	PyObject * original_namespace,
	struct field_plan const * plan,
	struct options options,
	StructType const * base,
	bool adds_weakref_slot,
	struct options inherited,
	bool frozen_across_bases,
	bool bases_divert_setattro,
	bool body_defines_eq,
	bool inherits_body_eq,
	bool derive_not_equal
);
enum result refuse_displaced_slots(
	PyObject * original_namespace,
	PyObject * all_names,
	struct options options,
	bool instance_dict_carried
);
enum result refuse_colliding_methods(
	PyObject * original_namespace,
	PyObject * all_names,
	PyObject * class_name
);
enum result refuse_unannotated_field_bindings(
	PyObject * original_namespace,
	PyObject * all_names,
	PyObject * declared_annotations,
	PyObject * class_name
);
enum result refuse_mixin_method_fields(PyObject * all_names);
enum result refuse_slot_name_fields(PyObject * all_names);
enum result refuse_reserved_metadata_names(PyObject * original_namespace, PyObject * new_names);
enum result refuse_two_fielded_layouts(PyObject * bases, PyTypeObject * winner);
enum result refuse_uncreated_struct_bases(PyObject * bases);
enum result refuse_unreachable_parameters(
	PyObject * bases,
	PyTypeObject * winner,
	StructType const * base,
	struct field_plan const * plan
);

PyObject * build_struct_class(
	PyTypeObject * metatype,
	StructType const * base,
	PyObject * name,
	PyObject * bases,
	PyObject * original_namespace,
	PyObject * caller_keywords,
	struct salix_state * state
);
enum result install_fields(
	StructType * struct_class,
	StructType const * base,
	struct field_plan * plan,
	struct options options,
	bool resolves_body_eq
);
void install_parameters(StructType * struct_class, struct field_plan * plan);
enum result install_post_init(StructType * struct_class);
enum result ensure_singleton(
	StructType * struct_class,
	PyObject * namespace,
	bool bases_divert_setattro
);
enum result install_constructor(StructType * struct_class, PyObject * namespace);
