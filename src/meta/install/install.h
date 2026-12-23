#pragma once

#include "../meta.h"
#include "../../result.h"
#include "../../types.h"

enum result refuse_dropped_fields(StructType const * struct_class, PyTypeObject const * exception);
bool group_family_in_mro(PyTypeObject * cls);
PyTypeObject * constructing_exception(PyTypeObject * cls);
bool defines_own_init(StructType * struct_class, PyObject * namespace);
