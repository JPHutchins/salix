#pragma once

#include <Python.h>
#include <stdatomic.h>
#include <stdbool.h>

#define PY_OWNED(name, initializer) \
	__attribute__((cleanup(py_release))) PyObject * const name = (initializer)

#define PY_MOVABLE(name, initializer) \
	__attribute__((cleanup(py_release))) PyObject * name = (initializer)

#define PY_OWNED_REFERENCES(name, initializer) \
	__attribute__((cleanup(py_release_references))) struct owned_references const name = (initializer)

#define COLLECTOR_PAUSED(name, wanted) \
	__attribute__((cleanup(resume_the_collector))) bool const name = \
		allocating_collects && (wanted) && PyGC_Disable()

static bool const allocating_collects = PY_VERSION_HEX < 0x030C0000;
enum { REFERENCES_KEPT_ON_THE_STACK = 4 };

struct owned_references {
	PyObject * * items;
	Py_ssize_t count;
};

static inline void py_release(PyObject * const * const reference) {
	Py_XDECREF(*reference);
}

static inline PyObject * py_move(PyObject * * const reference) {
	PyObject * const moved = *reference;
	*reference = NULL;

	return moved;
}

static inline PyObject * published(_Atomic (PyObject *) const * const place) {
	return atomic_load_explicit(place, memory_order_acquire);
}

static inline bool publish_if_first(_Atomic (PyObject *) * const place, PyObject * const value) {
	bool const first = atomic_compare_exchange_strong(place, &(PyObject *){NULL}, value);

	if (first) {
		Py_INCREF(value);
	}

	return first;
}

static inline void unpublish(_Atomic (PyObject *) * const place) {
	Py_XDECREF(atomic_exchange_explicit(place, NULL, memory_order_acq_rel));
}

static inline PyObject * held_if_allocating_collects(PyObject * const object) {
	return allocating_collects ? Py_XNewRef(object) : NULL;
}

static inline void resume_the_collector(bool const * const was_enabled) {
	(void) (*was_enabled && PyGC_Enable());
}

static inline PyObject * dict_copy(PyObject * const dict) {
	COLLECTOR_PAUSED(was_enabled, Py_TYPE(dict)->tp_iter == PyDict_Type.tp_iter);

	return PyDict_Copy(dict);
}

static inline PyObject * list_copy(PyObject * const list) {
	COLLECTOR_PAUSED(was_enabled, PyList_GET_SIZE(list) > 0);

	return PyList_GetSlice(list, 0, PY_SSIZE_T_MAX);
}

static inline PyObject * unshared_tuple(PyObject * const values) {
	PY_OWNED(held, Py_NewRef(values));
	COLLECTOR_PAUSED(was_enabled, PyList_CheckExact(values));

	return PySequence_Tuple(values);
}

static inline bool references_fit_on_the_stack(Py_ssize_t const count) {
	return count <= REFERENCES_KEPT_ON_THE_STACK;
}

static inline PyObject * * references_allocate(
	Py_ssize_t const count,
	PyObject * on_the_stack[static const REFERENCES_KEPT_ON_THE_STACK]
) {
	return references_fit_on_the_stack(count) ? on_the_stack : PyMem_New(PyObject *, count);
}

static inline void py_release_references(struct owned_references const * const owned) {
	for (Py_ssize_t i = 0; i < owned->count; i += 1) {
		Py_XDECREF(owned->items[i]);
	}

	if (!references_fit_on_the_stack(owned->count)) {
		PyMem_Free((void *) owned->items);
	}
}

static inline struct owned_references dict_entries(
	PyObject * dict,
	PyObject * on_the_stack[static REFERENCES_KEPT_ON_THE_STACK]
);
static inline PyObject * dict_of_entries(struct owned_references entries);

static inline PyObject * dict_copy_as_stored(PyObject * const dict) {
	if (Py_TYPE(dict)->tp_iter == PyDict_Type.tp_iter) {
		return dict_copy(dict);
	}

	PY_MOVABLE(copied, PyDict_New());
	Py_ssize_t position = 0;
	PyObject * key = NULL;
	PyObject * value = NULL;

	while (copied != NULL && PyDict_Next(dict, &position, &key, &value)) {
		if (!PyUnicode_CheckExact(key)) {
			PyObject * on_the_stack[REFERENCES_KEPT_ON_THE_STACK];
			PY_OWNED_REFERENCES(entries, dict_entries(dict, on_the_stack));

			return entries.items != NULL ? dict_of_entries(entries) : PyErr_NoMemory();
		}

		if (PyDict_SetItem(copied, key, value) < 0) {
			return NULL;
		}
	}

	return py_move(&copied);
}

static inline struct owned_references dict_entries(
	PyObject * const dict,
	PyObject * on_the_stack[static const REFERENCES_KEPT_ON_THE_STACK]
) {
	PyObject * * const items = references_allocate(2 * PyDict_GET_SIZE(dict), on_the_stack);

	if (items == NULL) {
		return (struct owned_references){.items = NULL, .count = 0};
	}

	Py_ssize_t count = 0;
	Py_ssize_t position = 0;
	PyObject * key = NULL;
	PyObject * value = NULL;

	for (; PyDict_Next(dict, &position, &key, &value); count += 2) {
		items[count] = Py_NewRef(key);
		items[count + 1] = Py_NewRef(value);
	}

	return (struct owned_references){.items = items, .count = count};
}

static inline PyObject * dict_of_entries(struct owned_references const entries) {
	PY_MOVABLE(copied, PyDict_New());

	for (Py_ssize_t i = 0; copied != NULL && i < entries.count; i += 2) {
		if (PyDict_SetItem(copied, entries.items[i], entries.items[i + 1]) < 0) {
			return NULL;
		}
	}

	return py_move(&copied);
}

static inline PyObject * optional_attribute(PyObject * const object, char const * const name) {
	PyObject * const value = PyObject_GetAttrString(object, name);

	if (value == NULL && PyErr_ExceptionMatches(PyExc_AttributeError)) {
		PyErr_Clear();
	}

	return value;
}
