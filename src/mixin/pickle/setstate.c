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

struct copied_state {
	PyObject * instance_dict;
	PyObject * slots;
	enum {
		COPIED_SLOTS_ABSENT,
		COPIED_SLOTS_FIELD_VALUES,
		COPIED_SLOTS_ENTRIES,
	} slots_form;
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

static enum result refuse_unknown_slots(
	StructType const * const type,
	PyObject * const slot_entries
) {
	for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(slot_entries); i += 2) {
		PyObject * const name = PyTuple_GET_ITEM(slot_entries, i);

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
	PyObject * const slot_entries
) {
	for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(slot_entries); i += 2) {
		PyObject * const name = PyTuple_GET_ITEM(slot_entries, i);
		PyObject * const value = PyTuple_GET_ITEM(slot_entries, i + 1);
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

static bool every_key_is_exactly_str(PyObject * const dict) {
	Py_ssize_t position = 0;
	PyObject * name;
	PyObject * value;
	bool exact = true;

	while (exact && PyDict_Next(dict, &position, &name, &value)) {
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

static enum result restore_field_values(
	StructType const * const type,
	PyObject * const self,
	PyObject * const values
) {
	for (Py_ssize_t i = 0; i < type->struct_field_count; i += 1) {
		PyObject * const value = PyTuple_GET_ITEM(values, i);

		if (value != NULL && write_slot(type, self, i, value) != RESULT_OK) {
			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

static PyObject * new_tuple_without_collecting(Py_ssize_t const size) {
#if PY_VERSION_HEX < 0x030C0000
	bool const collects = PyGC_Disable();
	PyObject * const tuple = PyTuple_New(size);

	if (collects) {
		PyGC_Enable();
	}

	return tuple;
#else
	return PyTuple_New(size);
#endif
}

static PyObject * copy_slot_entries(PyObject * const slots) {
	PY_MOVABLE(pairs, new_tuple_without_collecting(2 * PyDict_GET_SIZE(slots)));

	Py_ssize_t position = 0;
	PyObject * name;
	PyObject * value;

	for (Py_ssize_t i = 0; pairs != NULL && PyDict_Next(slots, &position, &name, &value); i += 2) {
		PyTuple_SET_ITEM(pairs, i, Py_NewRef(name));
		PyTuple_SET_ITEM(pairs, i + 1, Py_NewRef(value));
	}

	return py_move(&pairs);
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

static enum result refuse_copied_slots(
	StructType const * const type,
	struct copied_state const copies
) {
	switch (copies.slots_form) {
		case COPIED_SLOTS_ABSENT:
		case COPIED_SLOTS_FIELD_VALUES:
			return RESULT_OK;
		case COPIED_SLOTS_ENTRIES:
			return refuse_unknown_slots(type, copies.slots);
	}

	Py_UNREACHABLE();
}

static enum result restore_copied_slots(
	StructType const * const type,
	PyObject * const self,
	struct copied_state const copies
) {
	switch (copies.slots_form) {
		case COPIED_SLOTS_ABSENT:
			return RESULT_OK;
		case COPIED_SLOTS_FIELD_VALUES:
			return restore_field_values(type, self, copies.slots);
		case COPIED_SLOTS_ENTRIES:
			return restore_slots(type, self, copies.slots);
	}

	Py_UNREACHABLE();
}

static enum result refuse_receiver(
	StructType const * const type,
	PyObject * const self,
	bool const restores_dict
) {
	if (type->struct_options.frozen && any_field_set(type, self)) {
		PyErr_Format(
			PyExc_TypeError,
			"cannot restore state into a live frozen '%.200s'; only a fresh allocation restores",
			struct_type_name(type)
		);

		return RESULT_ERROR;
	}

	if (restores_dict && Py_TYPE(self)->tp_dictoffset == 0) {
		PyErr_Format(
			PyExc_AttributeError,
			"struct '%.200s' has no instance __dict__ to restore dict state into",
			struct_type_name(type)
		);

		return RESULT_ERROR;
	}

	return RESULT_OK;
}

static enum result refuse_copies(
	StructType const * const type,
	PyObject * const self,
	struct copied_state const copies
) {
	if (refuse_copied_slots(type, copies) != RESULT_OK) {
		return RESULT_ERROR;
	}

	return refuse_receiver(type, self, copies.instance_dict != NULL);
}

static enum result refuse_copies_or_keep_error(
	StructType const * const type,
	PyObject * const self,
	struct copied_state const copies
) {
	if (!PyErr_ExceptionMatches(PyExc_Exception)) {
		return RESULT_ERROR;
	}

	PY_MOVABLE(error_type, NULL);
	PY_MOVABLE(error_value, NULL);
	PY_MOVABLE(traceback, NULL);

	PyErr_Fetch(&error_type, &error_value, &traceback);

	if (refuse_copies(type, self, copies) == RESULT_OK) {
		PyErr_Restore(py_move(&error_type), py_move(&error_value), py_move(&traceback));
	}

	return RESULT_ERROR;
}

static enum result restore_copies(
	StructType const * const type,
	PyObject * const self,
	struct state_parts const parts,
	bool const tries_fields
) {
	PY_OWNED(held_type, Py_NewRef((PyObject *) type));
	PY_OWNED(dict_copy, parts.instance_dict != NULL ? PyDict_New() : NULL);
	PY_OWNED(values, tries_fields ? PyTuple_New(type->struct_field_count) : NULL);

	if ((dict_copy == NULL && parts.instance_dict != NULL) || (values == NULL && tries_fields)) {
		return RESULT_ERROR;
	}

	if (tries_fields) {
		PyObject_GC_UnTrack(values);
	}

	Py_ssize_t copied = 0;

	if (tries_fields && every_key_is_exactly_str(parts.slots)) {
		for (Py_ssize_t i = 0; i < type->struct_field_count; i += 1) {
			PyTuple_SET_ITEM(
				values,
				i,
				dict_value_ref(parts.slots, PyTuple_GET_ITEM(type->struct_field_names, i))
			);
			copied += PyTuple_GET_ITEM(values, i) != NULL;
		}
	}

	bool const copies_entries = parts.slots != NULL && copied != PyDict_GET_SIZE(parts.slots);
	PY_OWNED(slot_entries, copies_entries ? copy_slot_entries(parts.slots) : NULL);

	if (slot_entries == NULL && copies_entries) {
		return RESULT_ERROR;
	}

	bool const restores_dict = dict_copy != NULL && PyDict_GET_SIZE(parts.instance_dict) > 0;
	struct copied_state const copies = {
		.instance_dict = restores_dict ? dict_copy : NULL,
		.slots = slot_entries != NULL ? slot_entries : values,
		.slots_form = (
			slot_entries != NULL ? COPIED_SLOTS_ENTRIES :
			values != NULL ? COPIED_SLOTS_FIELD_VALUES :
			COPIED_SLOTS_ABSENT
		),
	};

	if (restores_dict && PyDict_Update(dict_copy, parts.instance_dict) < 0) {
		return refuse_copies_or_keep_error(type, self, copies);
	}

	if (refuse_copies(type, self, copies) != RESULT_OK) {
		return RESULT_ERROR;
	}

	PY_OWNED(instance_dict, restores_dict ? PyObject_GenericGetDict(self, NULL) : NULL);

	if (
		(restores_dict && instance_dict == NULL) ||
		restore_copied_slots(type, self, copies) != RESULT_OK ||
		(restores_dict && PyDict_Update(instance_dict, dict_copy) < 0)
	) {
		return RESULT_ERROR;
	}

	return RESULT_OK;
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
	bool const restores_dict = dict_state != NULL && PyDict_GET_SIZE(dict_state) > 0;
	bool const merges_dict = restores_dict && Py_TYPE(self)->tp_dictoffset != 0;
	PY_OWNED(instance_dict, merges_dict ? PyObject_GenericGetDict(self, NULL) : NULL);

	if (merges_dict && instance_dict == NULL) {
		return NULL;
	}

	bool const live = !type->struct_options.frozen && any_field_set(type, self);
	int const tries_fields = live ? slots != NULL : names_only_fields(type, slots);

	if (tries_fields < 0) {
		return NULL;
	}

	if (
		live ||
		(tries_fields == 0 && slots != NULL) ||
		(merges_dict && PyDict_GET_SIZE(instance_dict) > 0) ||
		(merges_dict && !every_key_is_exactly_str(dict_state))
	) {
		if (restore_copies(type, self, parts, tries_fields != 0) != RESULT_OK) {
			return NULL;
		}

		Py_RETURN_NONE;
	}

	if (
		refuse_receiver(type, self, restores_dict) != RESULT_OK ||
		(slots != NULL && restore_fields(type, self, slots) != RESULT_OK) ||
		(restores_dict && PyDict_Update(instance_dict, dict_state) < 0)
	) {
		return NULL;
	}

	Py_RETURN_NONE;
}
