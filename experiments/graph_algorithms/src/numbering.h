#pragma once

#include <Python.h>
#include <stdint.h>

#include "buffer.h"
#include "result.h"
#include "table.h"

struct numbering {
	struct buffer nodes;
	struct table by_address;
	struct table by_equality;
};

struct numbered {
	enum { NUMBERED_ERROR, NUMBERED_KNOWN, NUMBERED_NEW } tag;
	uint32_t number;
};

#define NUMBERING_OWNED(name) \
	__attribute__((cleanup(numbering_release))) struct numbering name = { \
		.nodes = {.capacity = BUFFER_INLINE_CAPACITY}, \
	}

struct numbered numbering_add_by_equality(struct numbering * numbering, PyObject * item);
struct numbered numbering_find(
	struct table const * by_address,
	struct table const * by_equality,
	PyObject * const * nodes,
	PyObject * item
);
void numbering_release(struct numbering * numbering);

static inline struct numbered numbering_add(
	struct numbering * const numbering,
	PyObject * const item
) {
	uint32_t const number = table_find(&numbering->by_address, (uintptr_t) item);

	return (
		number != NO_NUMBER ? (struct numbered){.tag = NUMBERED_KNOWN, .number = number} :
		numbering_add_by_equality(numbering, item)
	);
}

static inline PyObject * numbering_node(struct numbering * const numbering, uint32_t const number) {
	return buffer_references(&numbering->nodes)[number].object;
}
