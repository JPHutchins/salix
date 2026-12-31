#pragma once

#include <Python.h>
#include <stdbool.h>

#include "owned.h"
#include "types.h"

struct slot_pair {
	PyObject * mine;
	PyObject * theirs;
};

static inline PyObject * locked_read(PyObject * const owner, PyObject * const * const place) {
	PyObject * value;

	STRUCT_BEGIN_CRITICAL_SECTION(owner);
	value = Py_XNewRef(*place);
	STRUCT_END_CRITICAL_SECTION();

	return value;
}

static inline void locked_replace(
	PyObject * const owner,
	PyObject * * const place,
	PyObject * const value
) {
	PyObject * replaced;

	STRUCT_BEGIN_CRITICAL_SECTION(owner);
	replaced = *place;
	*place = value;
	STRUCT_END_CRITICAL_SECTION();

	Py_XDECREF(replaced);
}

static inline void locked_fill(
	PyObject * const owner,
	PyObject * * const place,
	PyObject * const value
) {
	PyObject * unused = value;

	STRUCT_BEGIN_CRITICAL_SECTION(owner);

	if (*place == NULL) {
		*place = py_move(&unused);
	}

	STRUCT_END_CRITICAL_SECTION();

	Py_XDECREF(unused);
}

static inline PyObject * struct_slot_ref(
	StructType const * const type,
	PyObject * const self,
	Py_ssize_t const index
) {
	return locked_read(self, struct_slot(type, self, index));
}

static inline struct slot_pair struct_differing_pair_ref_from(
	StructType const * const type,
	PyObject * const self,
	PyObject * const other,
	Py_ssize_t * const index
) {
	PyObject * mine;
	PyObject * theirs;

	STRUCT_BEGIN_CRITICAL_SECTION2(self, other);
	mine = *struct_slot(type, self, * index);
	theirs = *struct_slot(type, other, * index);

	while (mine == theirs && *index + 1 < type->struct_field_count) {
		*index += 1;
		mine = *struct_slot(type, self, * index);
		theirs = *struct_slot(type, other, * index);
	}

	if (mine == theirs) {
		mine = NULL;
		theirs = NULL;
	} else {
		mine = Py_NewRef(mine != NULL ? mine : Py_None);
		theirs = Py_NewRef(theirs != NULL ? theirs : Py_None);
	}

	STRUCT_END_CRITICAL_SECTION2();

	return (struct slot_pair){.mine = mine, .theirs = theirs};
}

static inline void struct_slots_ref_into(
	StructType const * const type,
	PyObject * const self,
	PyObject * * const values,
	PyObject * const missing
) {
	STRUCT_BEGIN_CRITICAL_SECTION(self);

	for (Py_ssize_t i = 0; i < type->struct_field_count; ++i) {
		PyObject * const value = *struct_slot(type, self, i);

		values[i] = value != NULL ? Py_NewRef(value) : Py_XNewRef(missing);
	}

	STRUCT_END_CRITICAL_SECTION();
}

static inline PyObject * struct_slots_by_name(
	StructType const * const type,
	PyObject * const self
) {
	PyObject * by_name = NULL;

	STRUCT_BEGIN_CRITICAL_SECTION(self);

	Py_ssize_t set_count = 0;

	for (Py_ssize_t i = 0; i < type->struct_field_count; ++i) {
		set_count += *struct_slot(type, self, i) != NULL;
	}

	by_name = _PyDict_NewPresized(set_count);

	for (Py_ssize_t i = 0; by_name != NULL && i < type->struct_field_count; ++i) {
		PyObject * const value = *struct_slot(type, self, i);

		if (
			value != NULL &&
			PyDict_SetItem(by_name, PyTuple_GET_ITEM(type->struct_field_names, i), value) < 0
		) {
			Py_CLEAR(by_name);
		}
	}

	STRUCT_END_CRITICAL_SECTION();

	return by_name;
}

[[gnu::always_inline]] static inline void struct_slots_copy_unlocked(
	StructType const * const type,
	PyObject * const source,
	PyObject * const destination,
	PyObject * * const dict
) {
	for (Py_ssize_t i = 0; i < type->struct_field_count; ++i) {
		PyObject * const value = *struct_slot(type, source, i);
		PyObject * * const destination_slot = struct_slot(type, destination, i);

		if (value != NULL && *destination_slot == NULL) {
			*destination_slot = Py_NewRef(value);
		}
	}

	for (Py_ssize_t i = 0; i < type->struct_member_count; ++i) {
		Py_ssize_t const offset = type->struct_member_offsets[i];
		PyObject * const value = *(PyObject * *) ((char *) source + offset);
		PyObject * * const destination_slot = (PyObject * *) ((char *) destination + offset);

		if (value != NULL && *destination_slot == NULL) {
			*destination_slot = Py_NewRef(value);
		}
	}

	PyObject * * const dict_slot = _PyObject_GetDictPtr(source);

	if (dict_slot != NULL) {
		*dict = Py_XNewRef(*dict_slot);
	}
}

static inline void struct_slots_copy_into(
	StructType const * const type,
	PyObject * const source,
	PyObject * const destination,
	PyObject * * const dict
) {
	STRUCT_BEGIN_CRITICAL_SECTION(source);
	struct_slots_copy_unlocked(type, source, destination, dict);
	STRUCT_END_CRITICAL_SECTION();
}

static inline void struct_slots_copy_into_shared(
	StructType const * const type,
	PyObject * const source,
	PyObject * const destination,
	PyObject * * const dict
) {
	STRUCT_BEGIN_CRITICAL_SECTION2(source, destination);
	struct_slots_copy_unlocked(type, source, destination, dict);
	STRUCT_END_CRITICAL_SECTION2();
}

[[gnu::always_inline]] static inline int struct_dict_merged(
	PyObject * const source_dict,
	PyObject * const destination,
	bool const shared
) {
	PyObject * const copied = dict_copy(source_dict);

	if (copied == NULL) {
		return -1;
	}

	PyObject * * const own_slot = _PyObject_GetDictPtr(destination);

	if (own_slot != NULL && *own_slot != NULL) {
		PyObject * const own = shared ? locked_read(destination, own_slot) : *own_slot;
		PY_OWNED(held, shared ? own : NULL);

		if (own != NULL && PyDict_Update(copied, own) < 0) {
			Py_DECREF(copied);

			return -1;
		}
	}

	int const installed = PyObject_GenericSetDict(destination, copied, NULL);
	Py_DECREF(copied);

	return installed;
}

static inline int struct_dict_copy_merged(
	PyObject * const source_dict,
	PyObject * const destination
) {
	return struct_dict_merged(source_dict, destination, false);
}
