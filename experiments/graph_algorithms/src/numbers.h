#pragma once

#include <Python.h>
#include <stddef.h>
#include <stdint.h>

#include "result.h"

enum { NUMBERS_FIRST_CAPACITY = 64 };

struct numbers {
	uint32_t * items;
	size_t size;
	size_t capacity;
};

#define NUMBERS_OWNED(name) \
	__attribute__((cleanup(numbers_release))) struct numbers name = {}

#define SCRATCH_OWNED(type, name, count) \
	__attribute__((cleanup(scratch_release))) type * const name = \
		PyMem_RawCalloc((size_t) (count) + 1, sizeof(type))

static inline enum result numbers_reserve_one(struct numbers * numbers);

static inline enum result numbers_append(struct numbers * const numbers, uint32_t const number) {
	if (numbers_reserve_one(numbers) != RESULT_OK) {
		return RESULT_ERROR;
	}

	numbers->items[numbers->size] = number;
	numbers->size += 1;

	return RESULT_OK;
}

static inline uint32_t * numbers_into_items(struct numbers * const numbers) {
	uint32_t * const trimmed = PyMem_RawRealloc(
		numbers->items,
		(numbers->size + 1) * sizeof(uint32_t)
	);
	uint32_t * const items = trimmed == NULL ? numbers->items : trimmed;
	*numbers = (struct numbers){};

	return items;
}

static inline void numbers_release(struct numbers * const numbers) {
	PyMem_RawFree(numbers->items);
}

static inline void scratch_release(void const * const place) {
	PyMem_RawFree(*(void * const *) place);
}

static inline enum result numbers_reserve_one(struct numbers * const numbers) {
	if (numbers->size < numbers->capacity) {
		return RESULT_OK;
	}

	size_t const capacity = Py_MAX(NUMBERS_FIRST_CAPACITY, 2 * numbers->capacity);
	uint32_t * const items = PyMem_RawRealloc(numbers->items, capacity * sizeof(uint32_t));

	if (items == NULL) {
		PyErr_NoMemory();

		return RESULT_ERROR;
	}

	numbers->items = items;
	numbers->capacity = capacity;

	return RESULT_OK;
}
