#include "numbering.h"

#include <stdbool.h>

static struct numbered append_node(struct numbering * numbering, PyObject * item);
static bool compares_by_identity(PyTypeObject const * type);
static struct numbered find_equal(
	struct table const * by_equality,
	PyObject * const * nodes,
	PyObject * item,
	Py_hash_t hash
);

struct numbered numbering_add_by_equality(
	struct numbering * const numbering,
	PyObject * const item
) {
	if (compares_by_identity(Py_TYPE(item))) {
		return append_node(numbering, item);
	}

	Py_hash_t const hash = PyObject_Hash(item);

	if (hash == -1) {
		return (struct numbered){.tag = NUMBERED_ERROR};
	}

	struct numbered const found = find_equal(
		&numbering->by_equality,
		&buffer_references(&numbering->nodes)->object,
		item,
		hash
	);

	return (
		found.tag != NUMBERED_NEW ? found :
		table_insert(
			&numbering->by_equality,
			(uintptr_t) hash,
			(uint32_t) numbering->nodes.size
		) != RESULT_OK ? (struct numbered){.tag = NUMBERED_ERROR} :
		append_node(numbering, item)
	);
}

struct numbered numbering_find(
	struct table const * const by_address,
	struct table const * const by_equality,
	PyObject * const * const nodes,
	PyObject * const item
) {
	uint32_t const number = table_find(by_address, (uintptr_t) item);

	if (number != NO_NUMBER) {
		return (struct numbered){.tag = NUMBERED_KNOWN, .number = number};
	}

	if (compares_by_identity(Py_TYPE(item))) {
		return (struct numbered){.tag = NUMBERED_NEW};
	}

	Py_hash_t const hash = PyObject_Hash(item);

	return (
		hash == -1 ? (struct numbered){.tag = NUMBERED_ERROR} :
		find_equal(by_equality, nodes, item, hash)
	);
}

void numbering_release(struct numbering * const numbering) {
	buffer_release(&numbering->nodes);
	table_release(&numbering->by_address);
	table_release(&numbering->by_equality);
}

static struct numbered append_node(struct numbering * const numbering, PyObject * const item) {
	if (numbering->nodes.size >= (Py_ssize_t) NO_NUMBER - 1) {
		PyErr_SetString(PyExc_OverflowError, "too many nodes");

		return (struct numbered){.tag = NUMBERED_ERROR};
	}

	uint32_t const number = (uint32_t) numbering->nodes.size;

	return (
		(
			buffer_append(&numbering->nodes, item) != RESULT_OK ||
			table_insert(&numbering->by_address, (uintptr_t) item, number) != RESULT_OK
		) ? (struct numbered){.tag = NUMBERED_ERROR} :
		(struct numbered){.tag = NUMBERED_NEW, .number = number}
	);
}

static bool compares_by_identity(PyTypeObject const * const type) {
	return (
		type->tp_hash == PyBaseObject_Type.tp_hash &&
		type->tp_richcompare == PyBaseObject_Type.tp_richcompare
	);
}

static struct numbered find_equal(
	struct table const * const by_equality,
	PyObject * const * const nodes,
	PyObject * const item,
	Py_hash_t const hash
) {
	for (
		size_t position = table_start(by_equality->capacity, (uintptr_t) hash);
		by_equality->capacity > 0 && table_number_at(by_equality, position) != NO_NUMBER;
		position = table_next(by_equality->capacity, position)
	) {
		if (by_equality->slots[position].key != (uintptr_t) hash) {
			continue;
		}

		uint32_t const number = table_number_at(by_equality, position);
		int const equal = PyObject_RichCompareBool(nodes[number], item, Py_EQ);

		if (equal != 0) {
			return (struct numbered){
				.tag = equal < 0 ? NUMBERED_ERROR : NUMBERED_KNOWN,
				.number = number,
			};
		}
	}

	return (struct numbered){.tag = NUMBERED_NEW};
}
