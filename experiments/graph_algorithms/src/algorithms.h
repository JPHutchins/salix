#pragma once

#include <Python.h>
#include <stdbool.h>
#include <stdint.h>

#include "compact.h"

struct components {
	uint32_t count;
	uint32_t * members;
	uint32_t * ends;
};

#define COMPONENTS_OWNED(name) \
	__attribute__((cleanup(components_release))) struct components name = {}

struct dominators {
	uint32_t count;
	uint32_t * order;
	uint32_t * dominator;
};

#define DOMINATORS_OWNED(name) \
	__attribute__((cleanup(dominators_release))) struct dominators name = {}

struct reached {
	uint64_t * seen;
	uint32_t * order;
	uint32_t count;
};

#define REACHED_OWNED(name) \
	__attribute__((cleanup(reached_release))) struct reached name = {}

bool reached_reserve(struct reached * reached, struct compact_graph const * graph);
void reached_walk(struct reached * reached, struct compact_graph const * graph);
bool components_find(struct components * components, struct compact_graph const * graph);
bool dominators_find(
	struct dominators * dominators,
	struct compact_graph const * graph,
	uint32_t root
);
bool topological_find(struct reached * reached, struct compact_graph const * graph);

static inline void reached_add(struct reached * const reached, uint32_t const number) {
	uint64_t const bit = UINT64_C(1) << (number % 64);

	if ((reached->seen[number / 64] & bit) == 0) {
		reached->seen[number / 64] |= bit;
		reached->order[reached->count] = number;
		reached->count += 1;
	}
}

static inline void reached_release(struct reached * const reached) {
	PyMem_RawFree(reached->seen);
	PyMem_RawFree(reached->order);
}

static inline void components_release(struct components * const components) {
	PyMem_RawFree(components->members);
	PyMem_RawFree(components->ends);
}

static inline void dominators_release(struct dominators * const dominators) {
	PyMem_RawFree(dominators->order);
	PyMem_RawFree(dominators->dominator);
}
