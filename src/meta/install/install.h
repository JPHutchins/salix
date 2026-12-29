#pragma once

#include "../meta.h"
#include "../../result.h"
#include "../../types.h"

struct constructing {
	PyTypeObject * type;
	bool exception_family;
};

enum result refuse_dropped_fields(
	StructType const * struct_class,
	PyTypeObject const * constructing
);
bool group_family_in_mro(PyTypeObject * cls);
struct constructing constructing_type(PyTypeObject * cls, PyObject * mro);
bool defines_own_init(StructType * struct_class, PyObject * mro, PyObject * namespace);
