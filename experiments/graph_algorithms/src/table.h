#pragma once

#include <Python.h>
#include <stddef.h>
#include <stdint.h>

#include "result.h"

enum { TABLE_FIRST_CAPACITY = 64 };
enum : uint32_t { NO_NUMBER = UINT32_MAX };

struct slot {
	uintptr_t key;
	uint32_t number_plus_one;
};

struct table {
	struct slot * slots;
	size_t capacity;
	size_t size;
};

static inline uint32_t table_number_at(struct table const * table, size_t position);
static inline size_t table_start(size_t capacity, uintptr_t key);
static inline size_t table_next(size_t capacity, size_t position);
static inline enum result table_grow(struct table * table);
static inline void slots_insert(struct slot * slots, size_t capacity, struct slot slot);

static inline uint32_t table_find(struct table const * const table, uintptr_t const key) {
	if (table->capacity == 0) {
		return NO_NUMBER;
	}

	size_t position = table_start(table->capacity, key);

	while (table_number_at(table, position) != NO_NUMBER && table->slots[position].key != key) {
		position = table_next(table->capacity, position);
	}

	return table_number_at(table, position);
}

static inline void table_fetch(struct table const * const table, uintptr_t const key) {
	if (table->capacity > 0) {
		__builtin_prefetch(&table->slots[table_start(table->capacity, key)]);
	}
}

static inline enum result table_insert(
	struct table * const table,
	uintptr_t const key,
	uint32_t const number
) {
	if (2 * (table->size + 1) > table->capacity && table_grow(table) != RESULT_OK) {
		return RESULT_ERROR;
	}

	slots_insert(
		table->slots,
		table->capacity,
		(struct slot){.key = key, .number_plus_one = number + 1}
	);
	table->size += 1;

	return RESULT_OK;
}

static inline void table_release(struct table * const table) {
	PyMem_RawFree(table->slots);
}

static inline uint32_t table_number_at(struct table const * const table, size_t const position) {
	return table->slots[position].number_plus_one - 1;
}

static inline size_t table_start(size_t const capacity, uintptr_t const key) {
	return (size_t) ((key * UINT64_C(0x9E3779B97F4A7C15)) >> 32) & (capacity - 1);
}

static inline size_t table_next(size_t const capacity, size_t const position) {
	return (position + 1) & (capacity - 1);
}

static inline enum result table_grow(struct table * const table) {
	size_t const capacity = table->capacity == 0 ? TABLE_FIRST_CAPACITY : 2 * table->capacity;
	struct slot * const slots = PyMem_RawCalloc(capacity, sizeof(struct slot));

	if (slots == NULL) {
		PyErr_NoMemory();

		return RESULT_ERROR;
	}

	for (size_t position = 0; position < table->capacity; position += 1) {
		if (table->slots[position].number_plus_one != 0) {
			slots_insert(slots, capacity, table->slots[position]);
		}
	}

	PyMem_RawFree(table->slots);
	table->slots = slots;
	table->capacity = capacity;

	return RESULT_OK;
}

static inline void slots_insert(
	struct slot * const slots,
	size_t const capacity,
	struct slot const slot
) {
	size_t position = table_start(capacity, slot.key);

	while (slots[position].number_plus_one != 0) {
		position = table_next(capacity, position);
	}

	slots[position] = slot;
}
