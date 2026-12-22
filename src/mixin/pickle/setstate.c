#include <Python.h>
#include <stdbool.h>

#include "pickle.h"
#include "../../construct/construct.h"
#include "../../owned.h"
#include "../../result.h"
#include "../../types.h"

struct state_parts {
	PyObject * instance_dict;
	PyObject * slots;
};

static enum result split_state(PyObject * const state, struct state_parts * const parts) {
	if (state == Py_None) {
		return RESULT_OK;
	}

	if (PyDict_Check(state)) {
		parts->instance_dict = state;

		return RESULT_OK;
	}

	if (PyTuple_Check(state) && PyTuple_GET_SIZE(state) == 2) {
		PyObject * const instance_dict = PyTuple_GET_ITEM(state, 0);
		PyObject * const slots = PyTuple_GET_ITEM(state, 1);

		if (
			(instance_dict == Py_None || PyDict_Check(instance_dict)) &&
			(slots == Py_None || PyDict_Check(slots))
		) {
			parts->instance_dict = instance_dict != Py_None ? instance_dict : NULL;
			parts->slots = slots != Py_None ? slots : NULL;

			return RESULT_OK;
		}
	}

	PyErr_Format(
		PyExc_TypeError,
		"struct state must be None, a dict, or a (dict, slots dict) pair, not %.200s",
		Py_TYPE(state)->tp_name
	);

	return RESULT_ERROR;
}

static PyObject * member_descriptor(PyTypeObject * const cls, PyObject * const name) {
	for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(cls->tp_mro); i += 1) {
		PY_OWNED(entry_dict, struct_type_dict((PyTypeObject *) PyTuple_GET_ITEM(cls->tp_mro, i)));

		if (entry_dict == NULL) {
			return NULL;
		}

		PY_MOVABLE(value, dict_value_ref(entry_dict, name));

		if (value == NULL && PyErr_Occurred()) {
			return NULL;
		}

		if (value != NULL && PyObject_TypeCheck(value, &PyMemberDescr_Type)) {
			return py_move(&value);
		}
	}

	return NULL;
}

static enum result refuse_unknown_slots(StructType const * const type, PyObject * const slots) {
	Py_ssize_t position = 0;
	PyObject * name;
	PyObject * value;

	while (slots != NULL && PyDict_Next(slots, &position, &name, &value)) {
		if (!PyUnicode_Check(name)) {
			PyErr_Format(
				PyExc_TypeError,
				"%.200s state names a slot with a %.200s, not a str",
				struct_type_name(type),
				Py_TYPE(name)->tp_name
			);

			return RESULT_ERROR;
		}

		struct field_lookup const field = find_field(type, name);

		if (field.tag == FIELD_LOOKUP_ERROR) {
			return RESULT_ERROR;
		}

		if (field.tag == FIELD_LOOKUP_FOUND) {
			continue;
		}

		PY_OWNED(descriptor, member_descriptor((PyTypeObject *) type, name));

		if (descriptor == NULL) {
			if (!PyErr_Occurred()) {
				PyErr_Format(
					PyExc_TypeError,
					"%.200s state names '%U', which is not a slot of the struct",
					struct_type_name(type),
					name
				);
			}

			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

static bool any_field_set(StructType const * const type, PyObject * const self) {
	bool set = false;

	STRUCT_BEGIN_CRITICAL_SECTION(self);

	for (Py_ssize_t i = 0; i < type->struct_field_count && !set; i += 1) {
		set = *struct_slot(type, self, i) != NULL;
	}

	STRUCT_END_CRITICAL_SECTION();

	return set;
}

static enum result restore_slots(
	StructType const * const type,
	PyObject * const self,
	PyObject * const slots
) {
	Py_ssize_t position = 0;
	PyObject * name;
	PyObject * value;

	while (slots != NULL && PyDict_Next(slots, &position, &name, &value)) {
		struct field_lookup const field = find_field(type, name);

		if (field.tag == FIELD_LOOKUP_FOUND) {
			if (write_slot(type, self, field.index, value) != RESULT_OK) {
				return RESULT_ERROR;
			}

			continue;
		}

		PY_OWNED(descriptor, member_descriptor((PyTypeObject *) type, name));

		if (descriptor == NULL || Py_TYPE(descriptor)->tp_descr_set(descriptor, self, value) < 0) {
			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

static bool every_key_is_exactly_str(PyObject * const slots) {
	Py_ssize_t position = 0;
	PyObject * name;
	PyObject * value;
	bool exact = true;

	while (exact && PyDict_Next(slots, &position, &name, &value)) {
		exact = PyUnicode_CheckExact(name);
	}

	return exact;
}

static int names_only_fields(StructType const * const type, PyObject * const slots) {
	if (slots == NULL || !every_key_is_exactly_str(slots)) {
		return 0;
	}

	Py_ssize_t matched = 0;

	for (Py_ssize_t i = 0; i < type->struct_field_count; i += 1) {
		int const present = PyDict_Contains(slots, PyTuple_GET_ITEM(type->struct_field_names, i));

		if (present < 0) {
			return -1;
		}

		matched += present;
	}

	return matched == PyDict_GET_SIZE(slots);
}

static enum result restore_fields(
	StructType const * const type,
	PyObject * const self,
	PyObject * const slots
) {
	for (Py_ssize_t i = 0; i < type->struct_field_count; i += 1) {
		PY_OWNED(value, dict_value_ref(slots, PyTuple_GET_ITEM(type->struct_field_names, i)));

		if (value == NULL && PyErr_Occurred()) {
			return RESULT_ERROR;
		}

		if (value != NULL && write_slot(type, self, i, value) != RESULT_OK) {
			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

static PyObject * state_snapshot(PyObject * const part, bool const restore_runs_user_code) {
	return restore_runs_user_code ? PyDict_Copy(part) : dict_safe_to_read_unlocked(part);
}

static enum result restore_impostor(PyObject * const self, struct state_parts const parts) {
	Py_ssize_t position = 0;
	PyObject * name;
	PyObject * value;

	while (parts.slots != NULL && PyDict_Next(parts.slots, &position, &name, &value)) {
		if (PyObject_SetAttr(self, name, value) < 0) {
			return RESULT_ERROR;
		}
	}

	if (parts.instance_dict == NULL) {
		return RESULT_OK;
	}

	PY_OWNED(instance_dict, PyObject_GenericGetDict(self, NULL));

	return (
		instance_dict != NULL && PyDict_Update(
			instance_dict,
			parts.instance_dict
		) == 0 ? RESULT_OK :
		RESULT_ERROR
	);
}

PyObject * Struct_setstate(PyObject * const self, PyObject * const state) {
	PY_OWNED(name, pickle_cached(self, PICKLE_SETSTATE_NAME));

	if (name == NULL) {
		return NULL;
	}

	PY_OWNED(deferred, co_base_override(self, name));

	if (deferred == NULL && PyErr_Occurred()) {
		return NULL;
	}

	if (deferred != NULL) {
		return PyObject_CallOneArg(deferred, state);
	}

	struct state_parts parts = {0};

	if (split_state(state, &parts) != RESULT_OK) {
		return NULL;
	}

	bool const impostor = !is_struct(self);
	PY_OWNED(slots, parts.slots != NULL ? state_snapshot(parts.slots, impostor) : NULL);

	if (slots == NULL && parts.slots != NULL) {
		return NULL;
	}

	PY_OWNED(
		dict_state,
		(
			parts.instance_dict == NULL ? NULL :
			parts.instance_dict == parts.slots ? Py_NewRef(slots) :
			state_snapshot(parts.instance_dict, impostor)
		)
	);

	if (dict_state == NULL && parts.instance_dict != NULL) {
		return NULL;
	}

	parts.slots = slots;
	parts.instance_dict = dict_state;

	if (impostor) {
		return restore_impostor(self, parts) == RESULT_OK ? Py_NewRef(Py_None) : NULL;
	}

	StructType const * const type = struct_type_of(self);
	int const fields_only = names_only_fields(type, parts.slots);

	if (
		fields_only < 0 ||
		(fields_only == 0 && refuse_unknown_slots(type, parts.slots) != RESULT_OK)
	) {
		return NULL;
	}

	if (type->struct_options.frozen && any_field_set(type, self)) {
		PyErr_Format(
			PyExc_TypeError,
			"cannot restore state into a live frozen '%.200s'; only a fresh allocation restores",
			struct_type_name(type)
		);

		return NULL;
	}

	bool const restores_dict = (
		parts.instance_dict != NULL &&
		PyDict_GET_SIZE(parts.instance_dict) > 0
	);

	if (restores_dict && Py_TYPE(self)->tp_dictoffset == 0) {
		PyErr_Format(
			PyExc_AttributeError,
			"struct '%.200s' has no instance __dict__ to restore dict state into",
			struct_type_name(type)
		);

		return NULL;
	}

	PY_OWNED(instance_dict, restores_dict ? PyObject_GenericGetDict(self, NULL) : NULL);

	if (instance_dict == NULL && PyErr_Occurred()) {
		return NULL;
	}

	if (
		(
				fields_only == 1 ? restore_fields(type, self, parts.slots) :
				restore_slots(type, self, parts.slots)
			) !=
			RESULT_OK ||
		(instance_dict != NULL && PyDict_Update(instance_dict, parts.instance_dict) < 0)
	) {
		return NULL;
	}

	Py_RETURN_NONE;
}
