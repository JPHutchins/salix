#include <Python.h>
#include <stdbool.h>

#include "mixin.h"
#include "../mixin.h"
#include "../owned.h"
#include "../types.h"

static bool refuses_to_be_read(StructType const * type);
static PyObject * inherited_signature(StructType * type, PyObject * name);
static int defines_init(PyObject * entry);
static PyObject * signature_bound_in(PyObject * entry, PyObject * name, StructType * type);
static PyObject * signature_of_fields(StructType * type);
static PyObject * signature_from_tables(
	StructType const * type,
	PyObject * parameter_type,
	PyObject * signature_type,
	PyObject * positional_kind,
	PyObject * keyword_only_kind,
	PyObject * empty
);
static PyObject * signature_of_any_arguments(PyObject * parameter_type, PyObject * signature_type);
static PyObject * variadic_parameter(
	PyObject * parameter_type,
	char const * name,
	char const * kind_name
);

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

PyObject * Struct_get_signature(PyObject * const self, void * const closure) {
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
