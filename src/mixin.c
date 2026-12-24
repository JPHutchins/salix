#include <Python.h>

#include "compare.h"
#include "meta/meta.h"
#include "construct.h"
#include "hash.h"
#include "mixin.h"
#include "mixin/mixin.h"
#include "owned.h"
#include "repr.h"
#include "result.h"
#include "types.h"

static int assign_attribute(PyObject * self, PyObject * name, PyObject * value);
static PyObject * Struct_set_attribute(
	PyObject * self,
	PyObject * const * arguments,
	Py_ssize_t count
);
static PyObject * Struct_delete_attribute(PyObject * self, PyObject * name);
static PyObject * Struct_get_signature(PyObject * self, void * closure);
static bool refuses_to_be_read(StructType const * type);
static PyObject * inherited_signature(StructType * type, PyObject * name);
static int defines_init(PyObject * entry);
static PyObject * signature_bound_in(PyObject * entry, PyObject * name, StructType * type);
static PyObject * signature_of_fields(StructType * type);
static PyObject * signature_of_any_arguments(PyObject * parameter_type, PyObject * signature_type);
static PyObject * variadic_parameter(
	PyObject * parameter_type,
	char const * name,
	char const * kind_name
);
static PyObject * Struct_get_field_names(PyObject * self, void * closure);
static PyObject * Struct_get_defaults(PyObject * self, void * closure);
static PyObject * Struct_get_fields_as_msgspec(PyObject * self, void * closure);
static PyObject * Struct_get_defaults_as_msgspec(PyObject * self, void * closure);
static PyObject * Struct_get_annotations(PyObject * self, void * closure);
static PyObject * Struct_get_annotations_as_msgspec(PyObject * self, void * closure);
static PyObject * Struct_get_metadata(PyObject * self, void * closure);
static PyObject * Struct_get_metadata_as_msgspec(PyObject * self, void * closure);
static PyObject * metadata_of(PyObject * self, enum struct_metadata which, char const * name);
static PyGetSetDef Struct_getset[10];
static PyMethodDef Struct_methods[];

PyTypeObject StructMixin_Type = {
	PyVarObject_HEAD_INIT(NULL, 0)
	.tp_name = "salix._StructMixin",
	.tp_doc = "The mixin carrying struct behavior; use Struct to build one.",
	.tp_basicsize = sizeof(PyObject),
	.tp_flags = Py_TPFLAGS_DEFAULT | Py_TPFLAGS_BASETYPE,
	.tp_repr = Struct_repr,
	.tp_hash = Struct_hash,
	.tp_richcompare = Struct_rich_compare,
	.tp_getset = Struct_getset,
	.tp_methods = Struct_methods,
};

static PyMethodDef Struct_methods[] = {
	{
		"__setattr__",
		(PyCFunction)(void (*)(void)) Struct_set_attribute,
		METH_FASTCALL,
		NULL,
	},
	{"__delattr__", Struct_delete_attribute, METH_O, NULL},
	{"__copy__", Struct_copy, METH_NOARGS, NULL},
	{"__deepcopy__", Struct_deepcopy, METH_O, NULL},
	{"__reduce_ex__", Struct_reduce_ex, METH_O, NULL},
	{"__setstate__", Struct_setstate, METH_O, NULL},
	{
		"__replace__",
		(PyCFunction)(void (*)(void)) Struct_replace,
		METH_FASTCALL | METH_KEYWORDS,
		NULL,
	},
	{.ml_name = NULL},
};

static PyGetSetDef Struct_getset[] = {
	{
		.name = "_struct_fields_",
		.get = Struct_get_field_names,
		.doc = "tuple of field names",
	},
	{
		.name = "_struct_defaults_",
		.get = Struct_get_defaults,
		.doc = "tuple of trailing defaults",
	},
	{
		.name = "__struct_fields__",
		.get = Struct_get_fields_as_msgspec,
		.doc = "tuple of field names, under msgspec's name for it",
	},
	{
		.name = "__struct_defaults__",
		.get = Struct_get_defaults_as_msgspec,
		.doc = "tuple of trailing defaults, under msgspec's name for it",
	},
	{
		.name = "_struct_annotations_",
		.get = Struct_get_annotations,
		.doc = "the field annotations, aligned with the fields",
	},
	{
		.name = "__struct_annotations__",
		.get = Struct_get_annotations_as_msgspec,
		.doc = "the field annotations under the public name for it",
	},
	{
		.name = "_struct_metadata_",
		.get = Struct_get_metadata,
		.doc = "the Annotated extras per field, aligned with the fields",
	},
	{
		.name = "__struct_metadata__",
		.get = Struct_get_metadata_as_msgspec,
		.doc = "the Annotated extras under the public name for it",
	},
	{
		.name = "__signature__",
		.get = Struct_get_signature,
		.doc = "the constructor signature inspect.signature reads",
	},
	{.name = NULL},
};

static PyObject * metadata_of(
	PyObject * const self,
	enum struct_metadata const which,
	char const * const name
) {
	if (is_struct(self)) {
		return struct_metadata(struct_type_of(self), which);
	}

	PyErr_Format(
		PyExc_AttributeError,
		"%s is defined on structs, and %.200s is not one",
		name,
		Py_TYPE(self)->tp_name
	);

	return NULL;
}

static PyObject * signature_from_tables(
	StructType const * const type,
	PyObject * const parameter_type,
	PyObject * const signature_type,
	PyObject * const positional_kind,
	PyObject * const keyword_only_kind,
	PyObject * const empty
) {
	PY_OWNED(parameters, PyList_New(struct_parameter_count(type)));

	if (parameters == NULL) {
		return NULL;
	}

	Py_ssize_t field_index = 0;
	Py_ssize_t init_var_index = 0;
	Py_ssize_t next_positional = 0;
	Py_ssize_t next_keyword_only = type->struct_positional_count;

	for (Py_ssize_t position = 0; position < struct_parameter_count(type); position += 1) {
		struct parameter_shape const shape = struct_parameter_shape(type, position);
		bool const init_var = shape.kind == PARAMETER_INIT_VAR;
		Py_ssize_t const index = init_var ? init_var_index : field_index;
		PyObject * const declared = (
			init_var ? struct_init_var_default(type, index) :
			struct_field_default(type, index)
		);
		PY_OWNED(
			arguments,
			PyTuple_Pack(
				2,
				PyTuple_GET_ITEM(
					init_var ? type->struct_init_var_names : type->struct_field_names,
					index
				),
				shape.keyword_only ? keyword_only_kind : positional_kind
			)
		);
		PY_OWNED(keywords, PyDict_New());

		if (
			arguments == NULL ||
			keywords == NULL ||
			(
				PyDict_SetItemString(keywords, "default", declared != NULL ? declared : empty) < 0
			) ||
			(
				PyDict_SetItemString(
					keywords,
					"annotation",
					PyTuple_GET_ITEM(
						init_var ? type->struct_init_var_annotations : type->struct_annotations,
						index
					)
				) < 0
			)
		) {
			return NULL;
		}

		PY_MOVABLE(parameter, PyObject_Call(parameter_type, arguments, keywords));

		if (parameter == NULL && PyErr_ExceptionMatches(PyExc_ValueError)) {
			return signature_of_any_arguments(parameter_type, signature_type);
		}

		if (parameter == NULL) {
			return NULL;
		}

		PyList_SET_ITEM(
			parameters,
			shape.keyword_only ? next_keyword_only++ : next_positional++,
			py_move(&parameter)
		);
		init_var_index += init_var ? 1 : 0;
		field_index += init_var ? 0 : 1;
	}

	return PyObject_CallOneArg(signature_type, parameters);
}

PyObject * StructMeta_get_signature(PyObject * const self, void * const closure) {
	StructType * const type = (StructType *) self;
	PY_OWNED(name, PyUnicode_FromString("__signature__"));
	PY_MOVABLE(own, name != NULL ? signature_bound_in(self, name, type) : NULL);

	if (own != NULL || PyErr_Occurred()) {
		return py_move(&own);
	}

	if (refuses_to_be_read(type)) {
		return NULL;
	}

	PY_MOVABLE(inherited, inherited_signature(type, name));

	return inherited != NULL || PyErr_Occurred() ? py_move(&inherited) : signature_of_fields(type);
}

static PyObject * Struct_get_signature(PyObject * const self, void * const closure) {
	if (!is_struct(self)) {
		PyErr_Format(
			PyExc_AttributeError,
			"__signature__ is defined on structs, and %.200s is not one",
			Py_TYPE(self)->tp_name
		);

		return NULL;
	}

	PY_OWNED(type, Py_NewRef((PyObject *) Py_TYPE(self)));

	return (
		refuses_to_be_read((StructType *) type) ? NULL :
		signature_of_fields((StructType *) type)
	);
}

static bool refuses_to_be_read(StructType const * const type) {
	char const * const unusable = unusable_reason(type);

	if (unusable != NULL) {
		PyErr_Format(
			PyExc_AttributeError,
			"the signature of '%.200s' cannot be read %s",
			struct_type_name(type),
			unusable
		);
	}

	return unusable != NULL;
}

static PyObject * inherited_signature(StructType * const type, PyObject * const name) {
	PY_OWNED(mro, Py_NewRef(type->heap_type.ht_type.tp_mro));

	for (
		Py_ssize_t i = 1;
		i < PyTuple_GET_SIZE(mro) && PyTuple_GET_ITEM(mro, i) != (PyObject *) &StructMixin_Type;
		i += 1
	) {
		if (type->struct_own_init && defines_init(PyTuple_GET_ITEM(mro, i - 1)) != 0) {
			return NULL;
		}

		PY_MOVABLE(signature, signature_bound_in(PyTuple_GET_ITEM(mro, i), name, type));

		if (signature != NULL || PyErr_Occurred()) {
			return py_move(&signature);
		}
	}

	return NULL;
}

static int defines_init(PyObject * const entry) {
	PY_OWNED(dict, struct_type_dict((PyTypeObject *) entry));

	return dict != NULL ? dict_has_string(dict, "__init__") : 0;
}

static PyObject * signature_bound_in(
	PyObject * const entry,
	PyObject * const name,
	StructType * const type
) {
	PY_OWNED(dict, struct_type_dict((PyTypeObject *) entry));
	PY_OWNED(bound, dict != NULL ? dict_value_ref(dict, name) : NULL);

	if (bound == NULL) {
		return NULL;
	}

	descrgetfunc const get = Py_TYPE(bound)->tp_descr_get;
	PY_MOVABLE(answer, get != NULL ? get(bound, NULL, (PyObject *) type) : Py_NewRef(bound));

	if (answer == NULL && PyErr_ExceptionMatches(PyExc_AttributeError)) {
		PyErr_Clear();
	}

	return answer != Py_None ? py_move(&answer) : NULL;
}

static PyObject * signature_of_fields(StructType * const type) {
	if (type->struct_own_init) {
		PyErr_SetString(
			PyExc_AttributeError,
			"the class defines its own __init__, whose signature answers instead"
		);

		return NULL;
	}

	PyObject * cached = NULL;

	STRUCT_BEGIN_CRITICAL_SECTION(type);
	cached = Py_XNewRef(type->struct_signature);
	STRUCT_END_CRITICAL_SECTION();

	if (cached != NULL) {
		return cached;
	}

	PY_OWNED(inspect_module, PyImport_ImportModule("inspect"));

	if (inspect_module == NULL) {
		return NULL;
	}

	PY_OWNED(parameter_type, PyObject_GetAttrString(inspect_module, "Parameter"));
	PY_OWNED(signature_type, PyObject_GetAttrString(inspect_module, "Signature"));

	if (parameter_type == NULL || signature_type == NULL) {
		return NULL;
	}

	PY_OWNED(kind, PyObject_GetAttrString(parameter_type, "POSITIONAL_OR_KEYWORD"));
	PY_OWNED(keyword_only_kind, PyObject_GetAttrString(parameter_type, "KEYWORD_ONLY"));
	PY_OWNED(empty, PyObject_GetAttrString(parameter_type, "empty"));

	if (kind == NULL || keyword_only_kind == NULL || empty == NULL) {
		return NULL;
	}

	PyObject * signature = NULL;

	STRUCT_BEGIN_CRITICAL_SECTION(type);
	signature = (
		type->struct_signature != NULL ? Py_NewRef(type->struct_signature) :
		signature_from_tables(type, parameter_type, signature_type, kind, keyword_only_kind, empty)
	);

	if (signature != NULL && type->struct_signature == NULL) {
		type->struct_signature = Py_NewRef(signature);
	}

	STRUCT_END_CRITICAL_SECTION();

	return signature;
}

static PyObject * signature_of_any_arguments(
	PyObject * const parameter_type,
	PyObject * const signature_type
) {
	PyErr_Clear();

	PY_OWNED(positional, variadic_parameter(parameter_type, "args", "VAR_POSITIONAL"));

	if (positional == NULL) {
		return NULL;
	}

	PY_OWNED(keyword, variadic_parameter(parameter_type, "kwargs", "VAR_KEYWORD"));

	return (
		keyword != NULL ? PyObject_CallFunction(signature_type, "((OO))", positional, keyword) :
		NULL
	);
}

static PyObject * variadic_parameter(
	PyObject * const parameter_type,
	char const * const name,
	char const * const kind_name
) {
	PY_OWNED(kind, PyObject_GetAttrString(parameter_type, kind_name));

	return kind != NULL ? PyObject_CallFunction(parameter_type, "sO", name, kind) : NULL;
}

int Struct_set_signature(PyObject * const self, PyObject * const value, void * const closure) {
	if (!is_struct_class(self)) {
		PyErr_Format(
			PyExc_AttributeError,
			"__signature__ is defined on structs, and %.200s is not one",
			Py_TYPE(self)->tp_name
		);

		return -1;
	}

	PY_OWNED(dict, struct_type_dict((PyTypeObject *) self));

	if (dict == NULL) {
		return -1;
	}

	if (value == Py_None) {
		if (
			PyDict_DelItemString(dict, "__signature__") < 0 &&
			!PyErr_ExceptionMatches(PyExc_KeyError)
		) {
			return -1;
		}

		PyErr_Clear();
	} else if (value == NULL) {
		if (PyDict_DelItemString(dict, "__signature__") < 0) {
			if (PyErr_ExceptionMatches(PyExc_KeyError)) {
				PyErr_Clear();
				PyErr_Format(PyExc_AttributeError, "__signature__");
			}

			return -1;
		}
	} else if (PyDict_SetItemString(dict, "__signature__", value) < 0) {
		return -1;
	}

	PyType_Modified((PyTypeObject *) self);

	return 0;
}

static PyObject * Struct_set_attribute(
	PyObject * const self,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	if (count != 2) {
		PyErr_Format(PyExc_TypeError, "expected 2 arguments, got %zd", count);

		return NULL;
	}

	return assign_attribute(self, arguments[0], arguments[1]) == 0 ? Py_NewRef(Py_None) : NULL;
}

static PyObject * Struct_delete_attribute(PyObject * const self, PyObject * const name) {
	return assign_attribute(self, name, NULL) == 0 ? Py_NewRef(Py_None) : NULL;
}

static enum setter_source classify_setter(
	PyObject * const found,
	PyObject * const object_setter,
	PyObject * const struct_setter
) {
	return (
		found == object_setter ? SETTER_SOURCE_OBJECT :
		found == struct_setter ? SETTER_SOURCE_STRUCT :
		SETTER_SOURCE_OTHER
	);
}

struct setter_sources setter_sources_of(PyTypeObject const * const type) {
	struct setter_sources const failed = {SETTER_SOURCE_ERROR, SETTER_SOURCE_ERROR};
	PY_OWNED(mro, Py_XNewRef(type->tp_mro));

	if (mro == NULL) {
		enum setter_source const slot = (
			type->tp_setattro == NULL || type->tp_setattro == PyBaseObject_Type.tp_setattro ? SETTER_SOURCE_OBJECT :
			SETTER_SOURCE_OTHER
		);

		return (struct setter_sources){slot, slot};
	}

	PY_OWNED(assign_key, PyUnicode_InternFromString("__setattr__"));
	PY_OWNED(delete_key, PyUnicode_InternFromString("__delattr__"));
	PY_OWNED(object_dict, struct_type_dict(&PyBaseObject_Type));
	PY_OWNED(struct_dict, struct_type_dict(&StructMixin_Type));

	if (assign_key == NULL || delete_key == NULL || object_dict == NULL || struct_dict == NULL) {
		if (!PyErr_Occurred()) {
			PyErr_SetString(
				PyExc_SystemError,
				"salix internal error: no setters to resolve against"
			);
		}

		return failed;
	}

	PyObject * const object_assign = PyDict_GetItemWithError(object_dict, assign_key);
	PyObject * const object_delete = PyDict_GetItemWithError(object_dict, delete_key);
	PyObject * const struct_assign = PyDict_GetItemWithError(struct_dict, assign_key);
	PyObject * const struct_delete = PyDict_GetItemWithError(struct_dict, delete_key);

	if (
		object_assign == NULL ||
		object_delete == NULL ||
		struct_assign == NULL ||
		struct_delete == NULL
	) {
		if (!PyErr_Occurred()) {
			PyErr_SetString(
				PyExc_SystemError,
				"salix internal error: no setters to resolve against"
			);
		}

		return failed;
	}

	struct setter_sources resolved = {SETTER_SOURCE_OBJECT, SETTER_SOURCE_OBJECT};
	bool assigns_found = false;
	bool deletes_found = false;

	for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(mro) && !(assigns_found && deletes_found); i += 1) {
		PY_OWNED(entry_dict, struct_type_dict((PyTypeObject *) PyTuple_GET_ITEM(mro, i)));

		if (entry_dict == NULL) {
			if (PyErr_Occurred()) {
				return failed;
			}

			continue;
		}

		PyObject * const assigns = (
			assigns_found ? NULL :
			PyDict_GetItemWithError(entry_dict, assign_key)
		);
		PyObject * const deletes = (
			deletes_found || PyErr_Occurred() ? NULL :
			PyDict_GetItemWithError(entry_dict, delete_key)
		);

		if (PyErr_Occurred()) {
			return failed;
		}

		if (assigns != NULL) {
			resolved.assigns = classify_setter(assigns, object_assign, struct_assign);
			assigns_found = true;
		}

		if (deletes != NULL) {
			resolved.deletes = classify_setter(deletes, object_delete, struct_delete);
			deletes_found = true;
		}
	}

	return resolved;
}

static int assign_attribute(PyObject * const self, PyObject * const name, PyObject * const value) {
	if (!is_struct(self) || !struct_type_of(self)->struct_options.frozen) {
		return PyObject_GenericSetAttr(self, name, value);
	}

	if (PyUnicode_Check(name) && PyUnicode_CompareWithASCIIString(name, "__orig_class__") == 0) {
		return 0;
	}

	if (PyUnicode_Check(name) && python_itself_assigns(self, name)) {
		PY_OWNED(exact_name, PyUnicode_FromObject(name));

		return exact_name != NULL ? PyObject_GenericSetAttr(self, exact_name, value) : RESULT_ERROR;
	}

	if (PyUnicode_Check(name)) {
		PyErr_Format(
			struct_type_of(self)->struct_state->frozen_instance_error,
			value == NULL ? "cannot delete field %R" : "cannot assign to field %R",
			name
		);

		return RESULT_ERROR;
	}

	PyErr_Format(
		PyExc_AttributeError,
		"'%.200s' object does not support attribute %s",
		Py_TYPE(self)->tp_name,
		value == NULL ? "deletion" : "assignment"
	);

	return RESULT_ERROR;
}

static PyObject * Struct_get_field_names(PyObject * const self, void * const closure) {
	return metadata_of(self, STRUCT_FIELD_NAMES, "_struct_fields_");
}

static PyObject * Struct_get_defaults(PyObject * const self, void * const closure) {
	return metadata_of(self, STRUCT_DEFAULTS, "_struct_defaults_");
}

static PyObject * Struct_get_fields_as_msgspec(PyObject * const self, void * const closure) {
	return metadata_of(self, STRUCT_FIELD_NAMES, "__struct_fields__");
}

static PyObject * Struct_get_defaults_as_msgspec(PyObject * const self, void * const closure) {
	return metadata_of(self, STRUCT_DEFAULTS, "__struct_defaults__");
}

static PyObject * Struct_get_annotations(PyObject * const self, void * const closure) {
	return metadata_of(self, STRUCT_ANNOTATIONS, "_struct_annotations_");
}

static PyObject * Struct_get_annotations_as_msgspec(PyObject * const self, void * const closure) {
	return metadata_of(self, STRUCT_ANNOTATIONS, "__struct_annotations__");
}

static PyObject * Struct_get_metadata(PyObject * const self, void * const closure) {
	return metadata_of(self, STRUCT_METADATA, "_struct_metadata_");
}

static PyObject * Struct_get_metadata_as_msgspec(PyObject * const self, void * const closure) {
	return metadata_of(self, STRUCT_METADATA, "__struct_metadata__");
}

#ifdef TESTING

#	include "testing.h"

static void test_the_frozen_error_is_salix_s_own_attribute_error(void) {
	PyObject * const instance = testing_frozen_empty_instance();
	PyObject * const frozen_error = struct_type_of(instance)->struct_state->frozen_instance_error;

	TEST_ASSERT_NOT_NULL(frozen_error);
	TEST_ASSERT_TRUE(PyExceptionClass_Check(frozen_error));
	TEST_ASSERT_TRUE(
		PyType_IsSubtype((PyTypeObject *) frozen_error, (PyTypeObject *) PyExc_AttributeError)
	);
	TEST_ASSERT_EQUAL_STRING("salix.FrozenInstanceError", ((PyTypeObject *) frozen_error)->tp_name);

	Py_DECREF(instance);
}

void mixin_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_the_frozen_error_is_salix_s_own_attribute_error);
}

#endif
