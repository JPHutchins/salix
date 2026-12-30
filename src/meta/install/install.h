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
