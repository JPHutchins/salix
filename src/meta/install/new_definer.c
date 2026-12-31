#include <Python.h>
#include <stdbool.h>

#include "../../owned.h"
#include "../../result.h"
#include "../../types.h"
#include "install.h"

struct new_definer nearest_new(PyTypeObject * const cls, PyObject * const mro) {
	PyTypeObject * nearest = NULL;
	PY_MOVABLE(nearest_entry, NULL);

	for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(mro) && nearest_entry != Py_None; i += 1) {
		PyTypeObject * const owner = (PyTypeObject *) PyTuple_GET_ITEM(mro, i);
		PY_OWNED(entry_dict, struct_type_dict(owner));

		if (entry_dict == NULL && PyErr_Occurred()) {
			return (struct new_definer){.tag = NEW_DEFINER_ERROR};
		}

		PyObject * const entry = (
			entry_dict != NULL ? dict_get_string(entry_dict, "__new__") :
			NULL
		);

		if (entry == NULL && PyErr_Occurred()) {
			return (struct new_definer){.tag = NEW_DEFINER_ERROR};
		}

		if (entry == NULL) {
			continue;
		}

		if (nearest == NULL) {
			nearest = owner;
			nearest_entry = Py_NewRef(entry);
		}

		if (
			PyCFunction_Check(entry) &&
			PyCFunction_GET_SELF(entry) == (PyObject *) owner &&
			owner->tp_new == cls->tp_new
		) {
			return (struct new_definer){.tag = NEW_DEFINER_ALLOCATOR, .owner = owner};
		}
	}

	bool const nearest_is_none = nearest_entry == Py_None;

	return (struct new_definer){
		.tag = nearest_is_none ? NEW_DEFINER_NONE : NEW_DEFINER_AUTHORED,
		.owner = nearest != NULL ? nearest : cls,
		.nearest_entry = py_move(&nearest_entry),
	};
}

void new_definer_clear(struct new_definer const * const definer) {
	Py_XDECREF(definer->nearest_entry);
}

enum result refuse_a_skipped_new(
	StructType const * const struct_class,
	struct new_definer const definer,
	bool const own_init
) {
	PyTypeObject * const cls = (PyTypeObject *) &struct_class->heap_type.ht_type;
	bool const skipped = (
		!own_init &&
		!is_exception_struct(cls) &&
		cls->tp_new != NULL &&
		cls->tp_new != PyBaseObject_Type.tp_new
	);

	switch (definer.tag) {
		case NEW_DEFINER_ERROR:
			return RESULT_ERROR;
		case NEW_DEFINER_NONE:
			return RESULT_OK;
		case NEW_DEFINER_ALLOCATOR:
			if (!skipped) {
				return RESULT_OK;
			}

			PyErr_Format(
				PyExc_TypeError,
				"a struct cannot extend %.200s: it sets up its instances in __new__, "
				"which the struct constructor does not call",
				definer.owner->tp_name
			);

			return RESULT_ERROR;
		case NEW_DEFINER_AUTHORED:
			if (!skipped) {
				return RESULT_OK;
			}

			PyErr_Format(
				PyExc_TypeError,
				"%.200s.__new__ cannot be used on a struct without an __init__ of its own: "
				"the struct constructor never calls it; define __init__, set fields in "
				"__post_init__, or build instances in a classmethod",
				definer.owner->tp_name
			);

			return RESULT_ERROR;
	}

	Py_UNREACHABLE();
}

enum result refuse_dropped_parameters(
	StructType * const struct_class,
	PyTypeObject * const constructing,
	struct new_definer const definer
) {
	PY_OWNED(held_constructing, Py_NewRef((PyObject *) constructing));

	switch (definer.tag) {
		case NEW_DEFINER_ERROR:
			return RESULT_ERROR;
		case NEW_DEFINER_NONE:
			return RESULT_OK;
		case NEW_DEFINER_ALLOCATOR:
			return dropped_parameters_error(struct_class, constructing);
		case NEW_DEFINER_AUTHORED: {
			int const covered = deprecation_covers_a_built_in(
				&struct_class->heap_type.ht_type,
				definer.nearest_entry
			);

			return (
				covered == 1 ? dropped_parameters_error(struct_class, constructing) :
				covered == 0 ? RESULT_OK :
				RESULT_ERROR
			);
		}
	}

	Py_UNREACHABLE();
}
