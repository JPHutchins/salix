#include <Python.h>

#include "pickle.h"
#include "../../result.h"

PyObject * pickle_cached_build(enum pickle_cached const kind) {
	static char const * const names[] = {
		[PICKLE_REDUCE_EX_NAME] = "__reduce_ex__",
		[PICKLE_REDUCE_NAME] = "__reduce__",
		[PICKLE_SETSTATE_NAME] = "__setstate__",
		[PICKLE_GETSTATE_NAME] = "__getstate__",
		[PICKLE_SLOTNAMES_NAME] = "__slotnames__",
		[PICKLE_NEWOBJ_NAME] = "__newobj__",
		[PICKLE_GETNEWARGS_NAME] = "__getnewargs__",
		[PICKLE_GETNEWARGS_EX_NAME] = "__getnewargs_ex__",
	};

	return (
		kind == PICKLE_OBJECT_REDUCE_EX ? PyObject_GetAttrString(
			(PyObject *) &PyBaseObject_Type,
			"__reduce_ex__"
		) :
		PyUnicode_InternFromString(names[kind])
	);
}

enum result pickle_cache_fill(struct salix_state * const state) {
	for (enum pickle_cached kind = 0; kind < PICKLE_CACHED_COUNT; kind += 1) {
		Py_XSETREF(state->pickle_cache[kind], pickle_cached_build(kind));

		if (state->pickle_cache[kind] == NULL) {
			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}
