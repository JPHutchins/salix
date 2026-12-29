#include <Python.h>

#include "mixin.h"
#include "../owned.h"
#include "../result.h"
#include "../types.h"

PyObject * borrowed_copy_module(struct salix_state * const state) {
	if (published(&state->copy_module) == NULL) {
		PY_OWNED(imported, PyImport_ImportModule("copy"));

		if (imported == NULL) {
			return NULL;
		}

		publish_if_first(&state->copy_module, imported);
	}

	return published(&state->copy_module);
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

PyObject * copy_cached_build(enum copy_cached const kind) {
	static char const * const names[] = {
		[COPY_SHALLOW_HOOK_NAME] = "__copy__",
		[COPY_DEEP_HOOK_NAME] = "__deepcopy__",
		[COPY_DEEPCOPY_NAME] = "deepcopy",
		[COPY_DISPATCH_TABLE_NAME] = "dispatch_table",
	};

	return PyUnicode_InternFromString(names[kind]);
}
