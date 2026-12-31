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
