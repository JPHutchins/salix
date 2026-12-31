#include <Python.h>
#include <stdbool.h>

#include "../meta.h"
#include "../../fields.h"
#include "../../mixin.h"
#include "../../options.h"
#include "../../owned.h"
#include "../../result.h"
#include "../../types.h"
#include "namespace.h"

enum result refuse_displaced_slots(
	PyObject * const original_namespace,
	PyObject * const all_names,
	struct options const options,
	bool const instance_dict_carried
) {
	PyObject * const declared = dict_get_string(original_namespace, "__slots__");

	if (declared == NULL) {
		return PyErr_Occurred() ? RESULT_ERROR : RESULT_OK;
	}

	PY_OWNED(held_declared, held_if_allocating_collects(declared));
	bool const carries_a_weakref_slot = options.weakref;

	PY_OWNED(
		entries,
		PyUnicode_Check(declared) ? PyTuple_Pack(1, declared) : unshared_tuple(declared)
	);

	if (entries == NULL) {
		return RESULT_ERROR;
	}

	for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(entries); ++i) {
		PyObject * const entry = PyTuple_GET_ITEM(entries, i);

		if (!PyUnicode_Check(entry)) {
			PyErr_Format(
				PyExc_TypeError,
				"__slots__ items must be strings, not '%.200s'",
				Py_TYPE(entry)->tp_name
			);

			return RESULT_ERROR;
		}

		enum slot_name_owner const owner = slot_name_owner_of(entry);

		if (owner == SLOT_NAME_WEAKREF) {
			if (carries_a_weakref_slot) {
				continue;
			}

			PyErr_SetString(
				PyExc_TypeError,
				"__slots__ names __weakref__ and this class carries no weakref "
				"slot to name; a struct gets one from weakref=True or from a base "
				"that has one"
			);

			return RESULT_ERROR;
		}

		if (owner == SLOT_NAME_INSTANCE_DICT) {
			if (instance_dict_carried) {
				continue;
			}

			PyErr_SetString(
				PyExc_TypeError,
				"__slots__ names __dict__ and a struct carries no instance dict; "
				"a non-struct base that carries one gives the struct one"
			);

			return RESULT_ERROR;
		}

		int const named_by_a_field = PySequence_Contains(all_names, entry);

		if (named_by_a_field < 0) {
			return RESULT_ERROR;
		}

		if (named_by_a_field == 1) {
			continue;
		}

		if (reserved_metadata_name_of(entry) != NULL) {
			PyErr_Format(
				PyExc_TypeError,
				"'%U' is reserved for salix's metadata and cannot be named "
				"in __slots__",
				entry
			);

			return RESULT_ERROR;
		}

		PyErr_Format(
			PyExc_TypeError,
			"__slots__ names %R, which is not a field of this class; a struct's "
			"fields are its slots, so salix would drop it -- declare it as a field, "
			"or drop __slots__",
			entry
		);

		return RESULT_ERROR;
	}

	return RESULT_OK;
}

enum result refuse_slot_name_fields(PyObject * const all_names) {
	for (Py_ssize_t i = 0; i < PyList_GET_SIZE(all_names); ++i) {
		PyObject * const field_name = PyList_GET_ITEM(all_names, i);
		enum slot_name_owner const owner = slot_name_owner_of(field_name);
		char const * const owner_name = (
			owner == SLOT_NAME_WEAKREF ? "the weakref slot's" :
			owner == SLOT_NAME_INSTANCE_DICT ? "the instance dict's" :
			NULL
		);

		if (owner_name != NULL) {
			PyErr_Format(
				PyExc_TypeError,
				"'%U' is %s name and cannot be a field",
				field_name,
				owner_name
			);

			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

enum result refuse_reserved_metadata_names(
	PyObject * const original_namespace,
	PyObject * const new_names
) {
	for (Py_ssize_t i = 0; i < PyList_GET_SIZE(new_names); ++i) {
		PyObject * const field_name = PyList_GET_ITEM(new_names, i);
		char const * const reserved = reserved_metadata_name_of(field_name);

		if (reserved == NULL) {
			continue;
		}

		PyErr_Format(
			PyExc_TypeError,
			"'%s' is reserved for salix's metadata and cannot be a field "
			"or a class-body binding",
			reserved
		);

		return RESULT_ERROR;
	}

	for (char const * const * reserved = reserved_metadata_names; *reserved != NULL; ++reserved) {
		int const bound = dict_has_string(original_namespace, *reserved);

		if (bound < 0) {
			return RESULT_ERROR;
		}

		if (bound == 1) {
			PyErr_Format(
				PyExc_TypeError,
				"'%s' is reserved for salix's metadata and cannot be a field "
				"or a class-body binding",
				*reserved
			);

			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

enum result refuse_mixin_method_fields(PyObject * const all_names) {
	PY_OWNED(mixin_dict, struct_type_dict(&StructMixin_Type));

	if (mixin_dict == NULL) {
		return RESULT_ERROR;
	}

	PY_OWNED(
		mixin_qualname,
		PyObject_GetAttrString((PyObject *) &StructMixin_Type, "__qualname__")
	);

	if (mixin_qualname == NULL) {
		return RESULT_ERROR;
	}

	Py_ssize_t position = 0;
	PyObject * field_name;
	PyObject * method;

	while (PyDict_Next(mixin_dict, &position, &field_name, &method)) {
		int const present = PySequence_Contains(all_names, field_name);

		if (present < 0) {
			return RESULT_ERROR;
		}

		if (present == 0) {
			continue;
		}

		PY_MOVABLE(spelling, NULL);
		int const belongs = binding_belongs_to_body(
			mixin_dict,
			field_name,
			mixin_qualname,
			&spelling
		);

		if (belongs < 0) {
			return RESULT_ERROR;
		}

		if (belongs == 1) {
			PyErr_Format(
				PyExc_TypeError,
				"%U is a field, and the mixin defines a method of the same "
				"name which the field's descriptor would shadow; rename the field",
				field_name
			);

			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

enum result refuse_colliding_methods(
	PyObject * const original_namespace,
	PyObject * const all_names,
	PyObject * const class_name
) {
	for (Py_ssize_t i = 0; i < PyList_GET_SIZE(all_names); ++i) {
		PyObject * const field_name = PyList_GET_ITEM(all_names, i);
		PY_MOVABLE(spelling, NULL);
		int const method = binding_belongs_to_body(
			original_namespace,
			field_name,
			class_name,
			&spelling
		);

		if (method < 0) {
			return RESULT_ERROR;
		}

		if (method == 1) {
			PY_OWNED(bound, dict_value_ref(original_namespace, field_name));

			if (bound == NULL) {
				if (PyErr_Occurred()) {
					return RESULT_ERROR;
				}

				continue;
			}

			PyErr_Format(
				PyExc_TypeError,
				"'%U' is a field, and the class body binds a %.100s to that name "
				"which salix would drop for the descriptor that reads the field; "
				"rename one of them",
				spelling != NULL ? spelling : field_name,
				Py_TYPE(bound)->tp_name
			);

			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

enum result refuse_unannotated_field_bindings(
	PyObject * const original_namespace,
	PyObject * const all_names,
	PyObject * const declared_annotations,
	PyObject * const class_name
) {
	for (Py_ssize_t i = 0; i < PyList_GET_SIZE(all_names); ++i) {
		PyObject * const field_name = PyList_GET_ITEM(all_names, i);
		int const declared = PyDict_Contains(declared_annotations, field_name);

		if (declared < 0) {
			return RESULT_ERROR;
		}

		if (declared == 1) {
			continue;
		}

		PY_OWNED(bound, dict_value_ref(original_namespace, field_name));

		if (bound == NULL) {
			if (PyErr_Occurred()) {
				return RESULT_ERROR;
			}

			continue;
		}

		PyErr_Format(
			PyExc_TypeError,
			"'%U' is a field that '%U' inherits, and the class body binds an object of type "
			"'%.100s' to that name without an annotation, which salix would drop; to give "
			"the field a new default, redeclare it with its annotation",
			field_name,
			class_name,
			Py_TYPE(bound)->tp_name
		);

		return RESULT_ERROR;
	}

	return RESULT_OK;
}
