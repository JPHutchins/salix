#include <Python.h>
#include <stdbool.h>

#include "../construct.h"
#include "../mixin.h"
#include "../owned.h"
#include "../types.h"

static bool keeps_mixin_replace(struct salix_state const * state, PyTypeObject * cls);

PyObject * Struct_replace_function(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count,
	PyObject * const keyword_names
) {
	if (count != 1) {
		return PyErr_Format(
			PyExc_TypeError,
			"replace() takes exactly 1 argument (%zd given)",
			count
		);
	}

	PyTypeObject * const cls = Py_TYPE(arguments[0]);

	if (!is_struct(arguments[0])) {
		return PyErr_Format(
			PyExc_TypeError,
			"replace() expects a struct, not %.200s",
			cls->tp_name
		);
	}

	struct salix_state const * const state = PyModule_GetState(module);

	if (keeps_mixin_replace(state, cls)) {
		return Struct_replace(arguments[0], arguments + 1, 0, keyword_names);
	}

	PY_OWNED(replacer, PyObject_GetAttr((PyObject *) cls, PyDescr_NAME(state->mixin_replace)));

	return replacer != NULL ? PyObject_Vectorcall(replacer, arguments, 1, keyword_names) : NULL;
}

static bool keeps_mixin_replace(struct salix_state const * const state, PyTypeObject * const cls) {
	if (!Py_IS_TYPE(cls, &StructMeta_Type)) {
		return false;
	}

	PY_OWNED(found, type_lookup_ref(cls, PyDescr_NAME(state->mixin_replace)));

	return found == state->mixin_replace;
}

enum result replace_cache_fill(struct salix_state * const state) {
	Py_XSETREF(
		state->mixin_replace,
		PyObject_GetAttrString((PyObject *) &StructMixin_Type, "__replace__")
	);

	return state->mixin_replace != NULL ? RESULT_OK : RESULT_ERROR;
}
