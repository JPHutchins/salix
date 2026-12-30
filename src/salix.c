#define PY_SSIZE_T_CLEAN
#include <Python.h>

#ifndef SALIX_VERSION
#	error "SALIX_VERSION must be defined at build time (build_config.py provides it)"
#endif

#define SALIX_STRINGIZE_INNER(version) #version
#define SALIX_STRINGIZE(version) SALIX_STRINGIZE_INNER(version)

#include "construct.h"
#include "count_by.h"
#include "fields.h"
#include "flat_tuple.h"
#include "getter.h"
#include "group_by.h"
#include "introspection.h"
#include "meta/settle/settle.h"
#include "meta.h"
#include "mixin.h"
#include "mixin/mixin.h"
#include "owned.h"
#include "preorder.h"
#include "reachable.h"
#include "result.h"
#include "types.h"

static int struct_exec(PyObject * module);
static enum result stop_counting_references_to_the_copy_hooks(void);
static enum result add_struct_base(PyObject * module);
static enum result add_frozen_instance_error(PyObject * module, struct salix_state * state);
static PyObject * create_struct_base(PyObject * module);
static PyObject * handoff_new(PyObject * self, PyObject * args);
static void struct_free(void * module);

static PyModuleDef_Slot struct_slots[] = {
	{Py_mod_exec, struct_exec},
#ifdef Py_mod_multiple_interpreters
	{Py_mod_multiple_interpreters, Py_MOD_MULTIPLE_INTERPRETERS_NOT_SUPPORTED},
#endif
#ifdef Py_mod_gil
	{Py_mod_gil, Py_MOD_GIL_NOT_USED},
#endif
	{0, NULL},
};

static PyMethodDef struct_functions[] = {
	{
		.ml_name = "set_field",
		.ml_meth = Struct_set_field,
		.ml_flags = METH_VARARGS,
		.ml_doc = "set_field(instance, name, value) -- assign a field the class declared.",
	},
	{
		.ml_name = "replace",
		.ml_meth = (PyCFunction)(void (*)(void)) Struct_replace_function,
		.ml_flags = METH_FASTCALL | METH_KEYWORDS,
		.ml_doc = "replace(instance, **changes) -- derive a copy with new field values.",
	},
	{
		.ml_name = "from_mapping",
		.ml_meth = (PyCFunction)(void (*)(void)) Struct_from_mapping,
		.ml_flags = METH_FASTCALL | METH_KEYWORDS,
		.ml_doc = "from_mapping(cls, values) -- construct a struct from a mapping of field values.",
	},
	{
		.ml_name = "fields",
		.ml_meth = Struct_fields,
		.ml_flags = METH_O,
		.ml_doc = "fields(class_or_instance) -- the struct's fields, as Field records.",
	},
	{
		.ml_name = "to_dict",
		.ml_meth = Struct_to_dict,
		.ml_flags = METH_O,
		.ml_doc = "to_dict(instance) -- the struct's set fields, by name, in declaration order.",
	},
	{
		.ml_name = "field",
		.ml_meth = (PyCFunction)(void (*)(void)) Struct_field_specifier,
		.ml_flags = METH_VARARGS | METH_KEYWORDS,
		.ml_doc = "field(*, default, kw_only) -- one field's default and keyword-only choice.",
	},
	{
		.ml_name = "getter",
		.ml_meth = (PyCFunction)(void (*)(void)) Struct_getter,
		.ml_flags = METH_FASTCALL,
		.ml_doc = "getter(owner, field) -- a function that reads one field of a struct.",
	},
	{
		.ml_name = "flat_tuple",
		.ml_meth = (PyCFunction)(void (*)(void)) Struct_flat_tuple,
		.ml_flags = METH_FASTCALL,
		.ml_doc = "flat_tuple(pieces, items) -- the pieces of every item, joined into one tuple.",
	},
	{
		.ml_name = "reachable",
		.ml_meth = (PyCFunction)(void (*)(void)) Struct_reachable,
		.ml_flags = METH_FASTCALL,
		.ml_doc = "reachable(successors, roots) -- the roots and everything that successors lead to.",
	},
	{
		.ml_name = "group_by",
		.ml_meth = (PyCFunction)(void (*)(void)) Struct_group_by,
		.ml_flags = METH_FASTCALL,
		.ml_doc = "group_by(key, items) -- the items that share a key, in a tuple for each key.",
	},
	{
		.ml_name = "count_by",
		.ml_meth = (PyCFunction)(void (*)(void)) Struct_count_by,
		.ml_flags = METH_FASTCALL,
		.ml_doc = "count_by(key, items) -- how many items share a key, for each key.",
	},
	{
		.ml_name = "preorder",
		.ml_meth = (PyCFunction)(void (*)(void)) Struct_preorder,
		.ml_flags = METH_FASTCALL,
		.ml_doc = "preorder(children, root) -- walk a tree lazily, each item before its children.",
	},
	{.ml_name = NULL},
};

static PyModuleDef struct_module = {
	PyModuleDef_HEAD_INIT,
	.m_name = "salix",
	.m_doc = "A minimal C-backed inheritable Struct base class.",
	.m_size = sizeof(struct salix_state),
	.m_slots = struct_slots,
	.m_methods = struct_functions,
	.m_free = struct_free,
};

PyMODINIT_FUNC PyInit_salix(void) {
	return PyModuleDef_Init(&struct_module);
}

static void struct_free(void * const module) {
	struct salix_state * const state = (struct salix_state *) PyModule_GetState(
		(PyObject *) module
	);

	for (Py_ssize_t i = 0; i < SETTLE_BINDING_COUNT; ++i) {
		Py_CLEAR(state->mixin_bindings[i]);
		Py_CLEAR(state->object_bindings[i]);
	}

	for (Py_ssize_t i = 0; i < PICKLE_CACHED_COUNT; ++i) {
		Py_CLEAR(state->pickle_cache[i]);
	}

	for (Py_ssize_t i = 0; i < COPY_CACHED_COUNT; ++i) {
		Py_CLEAR(state->copy_cache[i]);
	}

	copy_module_forget(state);
	Py_CLEAR(state->mixin_replace);
	Py_CLEAR(state->frozen_instance_error);
	Py_CLEAR(state->copyreg_module);
	unpublish(&state->deepcopy_tables);
	unpublish(&state->default_deepcopy);
	Py_CLEAR(state->missing);
	Py_CLEAR(state->empty_metadata);

	Py_CLEAR(state->handoff_attempt);
	Py_CLEAR(state->handoff_declined);
	Py_CLEAR(state->handoff_new);
}

static PyMethodDef handoff_new_method = {
	.ml_name = "_handoff_new",
	.ml_meth = handoff_new,
	.ml_flags = METH_VARARGS,
	.ml_doc = NULL,
};

static PyObject * build_handoff_machinery(struct salix_state * const state) {
	static char const * const source =
		"class _HandoffDeclined(TypeError):\n"
		"    pass\n"
		"\n"
		"\n"
		"def _handoff_attempt(new, builder, type_args, keywords, declined=_HandoffDeclined):\n"
		"    try:\n"
		"        return new(builder, type_args, keywords)\n"
		"    except TypeError as error:\n"
		"        if error.__traceback__ is not None and error.__traceback__.tb_next is None:\n"
		"            raise declined(str(error)).with_traceback(error.__traceback__) from None\n"
		"        raise\n";

	PY_OWNED(code, Py_CompileString(source, "<salix handoff>", Py_file_input));
	PY_OWNED(globals_dict, PyDict_New());
	PY_OWNED(new_fn, PyCFunction_New(&handoff_new_method, NULL));
	PY_OWNED(module_name, PyUnicode_FromString(struct_module.m_name));

	if (
		code == NULL ||
		globals_dict == NULL ||
		new_fn == NULL ||
		module_name == NULL ||
		PyDict_SetItemString(globals_dict, "__name__", module_name) < 0
	) {
		return NULL;
	}

	PY_OWNED(result, PyEval_EvalCode(code, globals_dict, globals_dict));

	if (result == NULL) {
		return NULL;
	}

	PyObject * const attempt = PyDict_GetItemString(globals_dict, "_handoff_attempt");
	PyObject * const declined = PyDict_GetItemString(globals_dict, "_HandoffDeclined");

	if (attempt == NULL || declined == NULL) {
		return NULL;
	}

	Py_XSETREF(state->handoff_attempt, Py_NewRef(attempt));
	Py_XSETREF(state->handoff_declined, Py_NewRef(declined));
	Py_XSETREF(state->handoff_new, Py_NewRef(new_fn));

	return state->handoff_attempt;
}

static PyObject * handoff_new(PyObject * const self, PyObject * const args) {
	PyObject * builder;
	PyObject * type_args;
	PyObject * keywords;

	if (!PyArg_ParseTuple(args, "OO!O", &builder, &PyTuple_Type, &type_args, &keywords)) {
		return NULL;
	}

	if (!PyType_Check(builder)) {
		PyErr_SetString(PyExc_TypeError, "the hand-off builder is not a type");

		return NULL;
	}

	return PyType_Type.tp_new(
		(PyTypeObject *) builder,
		type_args,
		keywords == Py_None ? NULL : keywords
	);
}

static int struct_exec(PyObject * const module) {
	StructMeta_Type.tp_base = &PyType_Type;

	if (PyType_Ready(&StructMeta_Type) < 0 || PyType_Ready(&StructMixin_Type) < 0) {
		return RESULT_ERROR;
	}

	struct salix_state * const state = (struct salix_state *) PyModule_GetState(module);

	if (
		state == NULL ||
		stop_counting_references_to_the_copy_hooks() != RESULT_OK ||
		settle_cache_fill(state) != RESULT_OK ||
		pickle_cache_fill(state) != RESULT_OK ||
		copy_cache_fill(state) != RESULT_OK ||
		introspection_install(module, state) != RESULT_OK ||
		field_specifier_install() != RESULT_OK ||
		getter_install(module) != RESULT_OK ||
		replace_cache_fill(state) != RESULT_OK ||
		preorder_install() != RESULT_OK ||
		add_frozen_instance_error(module, state) != RESULT_OK
	) {
		return RESULT_ERROR;
	}

	if (build_handoff_machinery(state) == NULL) {
		return RESULT_ERROR;
	}

	if (PyModule_AddStringConstant(module, "__version__", SALIX_STRINGIZE(SALIX_VERSION)) < 0) {
		return RESULT_ERROR;
	}

	return add_struct_base(module);
}

#if defined(Py_GIL_DISABLED) && PY_VERSION_HEX >= 0x030E0000
PyAPI_FUNC(void) _Py_SetImmortal(PyObject *);

static enum result stop_counting_references_to_the_copy_hooks(void) {
	static char const * const names[] = {"__copy__", "__deepcopy__", "__replace__"};
	PY_OWNED(mixin_dict, struct_type_dict(&StructMixin_Type));

	for (size_t i = 0; i < sizeof names / sizeof names[0]; i += 1) {
		PyObject * const hook = dict_get_string(mixin_dict, names[i]);

		if (hook == NULL) {
			return RESULT_ERROR;
		}

		_Py_SetImmortal(hook);
	}

	return RESULT_OK;
}
#else
static enum result stop_counting_references_to_the_copy_hooks(void) {
	return RESULT_OK;
}
#endif

static PyTypeObject FrozenInstanceError_Type = {
	PyVarObject_HEAD_INIT(NULL, 0)
	.tp_name = "salix.FrozenInstanceError",
	.tp_doc = "Raised by a write to, or a delete of, a field of a frozen struct.",
	.tp_basicsize = sizeof(PyAttributeErrorObject),
	.tp_flags = Py_TPFLAGS_DEFAULT | Py_TPFLAGS_BASETYPE,
};

static enum result add_frozen_instance_error(
	PyObject * const module,
	struct salix_state * const state
) {
	FrozenInstanceError_Type.tp_base = (PyTypeObject *) PyExc_AttributeError;

	if (PyType_Ready(&FrozenInstanceError_Type) < 0) {
		return RESULT_ERROR;
	}

	Py_XSETREF(state->frozen_instance_error, Py_NewRef((PyObject *) &FrozenInstanceError_Type));

	return (
		PyModule_AddObjectRef(
			module,
			"FrozenInstanceError",
			state->frozen_instance_error
		) < 0 ? RESULT_ERROR :
		RESULT_OK
	);
}

static enum result add_struct_base(PyObject * const module) {
	PyObject * const struct_base = create_struct_base(module);

	if (struct_base == NULL) {
		return RESULT_ERROR;
	}

	int const added = PyModule_AddObjectRef(module, "Struct", struct_base);
	Py_DECREF(struct_base);

	return added < 0 ? RESULT_ERROR : RESULT_OK;
}

static PyObject * create_struct_base(PyObject * const module) {
	PY_OWNED(name, PyUnicode_FromString("Struct"));
	PY_OWNED(module_name, PyUnicode_FromString(struct_module.m_name));
	PY_OWNED(bases, PyTuple_Pack(1, (PyObject *) &StructMixin_Type));
	PY_OWNED(namespace, PyDict_New());
	PY_OWNED(
		doc,
		PyUnicode_FromString(
			"A struct: fields are the annotated class-body names; instances are "
			"frozen by default and compare by field value."
		)
	);

	if (name == NULL || module_name == NULL || bases == NULL || namespace == NULL || doc == NULL) {
		return NULL;
	}

	if (
		PyDict_SetItemString(namespace, "__module__", module_name) < 0 ||
		PyDict_SetItemString(namespace, "__doc__", doc) < 0
	) {
		return NULL;
	}

	return struct_create_root(name, bases, namespace, module);
}
