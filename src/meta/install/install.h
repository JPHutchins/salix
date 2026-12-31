#pragma once

#include "../meta.h"
#include "../../result.h"
#include "../../types.h"

struct constructing {
	PyTypeObject * type;
	bool exception_family;
};

bool init_drops_parameters(StructType const * struct_class, PyTypeObject const * constructing);
enum result dropped_parameters_error(
	StructType const * struct_class,
	PyTypeObject const * constructing
);
int deprecation_covers_a_built_in(PyTypeObject * cls, PyObject * new_entry);
bool group_family_in_mro(PyTypeObject * cls);
struct constructing constructing_type(PyTypeObject * cls, PyObject * mro);
int runs_an_author_init(struct constructing constructing, PyObject * mro);
bool extends_a_struct_left_to_an_author(struct constructing constructing, PyObject * mro);
bool defines_own_init(StructType * struct_class, PyObject * mro, PyObject * namespace);

struct new_definer {
	enum {
		NEW_DEFINER_ERROR,
		NEW_DEFINER_NONE,
		NEW_DEFINER_ALLOCATOR,
		NEW_DEFINER_AUTHORED,
	} tag;
	PyTypeObject * owner;
	PyObject * nearest_entry;
};

struct new_definer nearest_new(PyTypeObject * cls, PyObject * mro);
void new_definer_clear(struct new_definer const * definer);
enum result refuse_a_skipped_new(
	StructType const * struct_class,
	struct new_definer definer,
	bool own_init
);
enum result refuse_dropped_parameters(
	StructType * struct_class,
	PyTypeObject * constructing,
	struct new_definer definer
);

Py_ssize_t * resolve_slot_offsets(
	StructType * struct_class,
	StructType const * base,
	PyObject * field_names,
	PyObject * new_names
);
Py_ssize_t * resolve_member_offsets(
	StructType * struct_class,
	Py_ssize_t const * slot_offsets,
	Py_ssize_t field_count,
	Py_ssize_t * member_count
);
Py_ssize_t collect_member_offsets(
	StructType const * struct_class,
	Py_ssize_t const * slot_offsets,
	Py_ssize_t field_count,
	bool with_dict_and_weakref_list,
	Py_ssize_t * offsets
);
