#include <Python.h>

#include "mixin.h"
#include "../owned.h"
#include "../result.h"
#include "../types.h"

PyObject * registered_copier(
	struct salix_state * const state,
	PyObject * const imported,
	PyTypeObject * const cls
) {
	PyObject * const copy_module = state != NULL ? borrowed_copy_module(state) : imported;
	PY_OWNED(
		table,
		(
			copy_module == NULL ? NULL :
			state != NULL ? PyObject_GetAttr(
				copy_module,
				state->copy_cache[COPY_DISPATCH_TABLE_NAME]
			) :
			PyObject_GetAttrString(copy_module, "dispatch_table")
		)
	);

	return (
		table == NULL ? NULL :
		PyDict_CheckExact(table) ? dict_value_ref(table, (PyObject *) cls) :
		PyObject_CallMethod(table, "get", "O", cls)
	);
}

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
