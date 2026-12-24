#include <Python.h>

#include "mixin.h"
#include "../owned.h"
#include "../result.h"
#include "../types.h"

static PyObject * copy_cached_build(enum copy_cached kind);

PyObject * copy_module_of(PyObject * const self) {
	struct salix_state * const state = created_struct_state_of(self);

	if (state == NULL) {
		return PyImport_ImportModule("copy");
	}

	PyObject * cached = NULL;

	STRUCT_BEGIN_CRITICAL_SECTION(state->pickle_cache[PICKLE_REDUCE_EX_NAME]);
	cached = Py_XNewRef(state->copy_module);
	STRUCT_END_CRITICAL_SECTION();

	if (cached != NULL) {
		return cached;
	}

	PY_OWNED(imported, PyImport_ImportModule("copy"));

	if (imported == NULL) {
		return NULL;
	}

	PyObject * stored = NULL;

	STRUCT_BEGIN_CRITICAL_SECTION(state->pickle_cache[PICKLE_REDUCE_EX_NAME]);

	if (state->copy_module == NULL) {
		state->copy_module = Py_NewRef(imported);
	}

	stored = Py_NewRef(state->copy_module);
	STRUCT_END_CRITICAL_SECTION();

	return stored;
}

enum result copy_cache_fill(struct salix_state * const state) {
	for (enum copy_cached kind = 0; kind < COPY_CACHED_COUNT; kind += 1) {
		Py_XSETREF(state->copy_cache[kind], copy_cached_build(kind));

		if (state->copy_cache[kind] == NULL) {
			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

PyObject * copy_cached(PyObject * const self, enum copy_cached const kind) {
	struct salix_state const * const state = created_struct_state_of(self);

	return state != NULL ? Py_NewRef(state->copy_cache[kind]) : copy_cached_build(kind);
}

static PyObject * copy_cached_build(enum copy_cached const kind) {
	static char const * const names[] = {
		[COPY_SHALLOW_HOOK_NAME] = "__copy__",
		[COPY_DEEP_HOOK_NAME] = "__deepcopy__",
		[COPY_DEEPCOPY_NAME] = "deepcopy",
		[COPY_DISPATCH_TABLE_NAME] = "dispatch_table",
	};

	return PyUnicode_InternFromString(names[kind]);
}
