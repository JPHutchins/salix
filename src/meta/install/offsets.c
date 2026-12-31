#include <Python.h>
#include <stdbool.h>

#include "../../construct/construct.h"
#include "../meta.h"
#include "../../types.h"
#include "install.h"

static struct member_lookup inherited_member(StructType const * base, PyObject * field_name);
static bool stores_a_field(
	Py_ssize_t offset,
	Py_ssize_t const * slot_offsets,
	Py_ssize_t field_count
);

Py_ssize_t * resolve_slot_offsets(
	StructType * const struct_class,
	StructType const * const base,
	PyObject * const field_names,
	PyObject * const new_names
) {
	Py_ssize_t const field_count = PyTuple_GET_SIZE(field_names);
	Py_ssize_t * const offsets = PyMem_New(Py_ssize_t, field_count > 0 ? field_count : 1);

	if (offsets == NULL) {
		PyErr_NoMemory();

		return NULL;
	}

	PyMemberDef const * const members = struct_heap_type_members(struct_class);
	Py_ssize_t const member_count = Py_SIZE(struct_class);

	for (Py_ssize_t i = 0; i < field_count; i += 1) {
		PyObject * const field_name = PyTuple_GET_ITEM(field_names, i);
		int const declared_here = PySequence_Contains(new_names, field_name);

		if (declared_here < 0) {
			PyMem_Free(offsets);

			return NULL;
		}

		struct member_lookup const found = (
			declared_here == 1 ? find_member(members, member_count, field_name) :
			inherited_member(base, field_name)
		);

		switch (found.tag) {
			case MEMBER_LOOKUP_ERROR:
				PyMem_Free(offsets);
				return NULL;
			case MEMBER_LOOKUP_MISSING:
				PyErr_Format(PyExc_RuntimeError, "could not find slot offset for %R", field_name);
				PyMem_Free(offsets);

				return NULL;
			case MEMBER_LOOKUP_FOUND:
				offsets[i] = found.slot_offset;
		}
	}

	return offsets;
}

static struct member_lookup inherited_member(
	StructType const * const base,
	PyObject * const field_name
) {
	struct field_lookup const found = (
		base != NULL ? find_field(base, field_name) :
		(struct field_lookup){.tag = FIELD_LOOKUP_MISSING}
	);

	switch (found.tag) {
		case FIELD_LOOKUP_ERROR:
			return (struct member_lookup){.tag = MEMBER_LOOKUP_ERROR};
		case FIELD_LOOKUP_MISSING:
			return (struct member_lookup){.tag = MEMBER_LOOKUP_MISSING};
		case FIELD_LOOKUP_FOUND:
			break;
	}

	return (struct member_lookup){
		.tag = MEMBER_LOOKUP_FOUND,
		.slot_offset = base->struct_slot_offsets[found.index],
	};
}

Py_ssize_t * resolve_member_offsets(
	StructType * const struct_class,
	Py_ssize_t const * const slot_offsets,
	Py_ssize_t const field_count,
	Py_ssize_t * const member_count
) {
	*member_count = collect_member_offsets(struct_class, slot_offsets, field_count, false, NULL);

	Py_ssize_t * const offsets = PyMem_New(Py_ssize_t, *member_count > 0 ? *member_count : 1);

	if (offsets == NULL) {
		PyErr_NoMemory();

		return NULL;
	}

	collect_member_offsets(struct_class, slot_offsets, field_count, false, offsets);

	return offsets;
}

Py_ssize_t collect_member_offsets(
	StructType const * const struct_class,
	Py_ssize_t const * const slot_offsets,
	Py_ssize_t const field_count,
	bool const with_dict_and_weakref_list,
	Py_ssize_t * const offsets
) {
	Py_ssize_t collected = 0;

	for (
		PyTypeObject const * owner = &struct_class->heap_type.ht_type;
		owner != NULL;
		owner = owner->tp_base
	) {
		for (
			PyMemberDef const * member = owner->tp_members;
			member != NULL && member->name != NULL;
			member += 1
		) {
			if (
				member->type != SLOT_MEMBER_TYPE ||
				(
					!with_dict_and_weakref_list &&
					(
						member->offset == struct_class->heap_type.ht_type.tp_dictoffset ||
						member->offset == struct_class->heap_type.ht_type.tp_weaklistoffset
					)
				) ||
				stores_a_field(member->offset, slot_offsets, field_count)
			) {
				continue;
			}

			if (offsets != NULL) {
				offsets[collected] = member->offset;
			}

			collected += 1;
		}
	}

	return collected;
}

static bool stores_a_field(
	Py_ssize_t const offset,
	Py_ssize_t const * const slot_offsets,
	Py_ssize_t const field_count
) {
	for (Py_ssize_t i = 0; i < field_count; i += 1) {
		if (slot_offsets[i] == offset) {
			return true;
		}
	}

	return false;
}
