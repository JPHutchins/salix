#pragma once

#include "../mixin.h"
#include "../../types.h"

PyObject * pickle_cached_build(enum pickle_cached kind);

static inline PyObject * pickle_cached(PyObject * const self, enum pickle_cached const kind) {
	struct salix_state const * const state = created_struct_state_of(self);

	return state != NULL ? Py_NewRef(state->pickle_cache[kind]) : pickle_cached_build(kind);
}
