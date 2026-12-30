#include "algorithms.h"
#include "numbers.h"

bool reached_reserve(struct reached * const reached, struct compact_graph const * const graph) {
	reached->seen = PyMem_RawCalloc((size_t) graph->count / 64 + 1, sizeof(uint64_t));
	reached->order = PyMem_RawMalloc(((size_t) graph->count + 1) * sizeof(uint32_t));

	return reached->seen != NULL && reached->order != NULL;
}

void reached_walk(struct reached * const reached, struct compact_graph const * const graph) {
	for (uint32_t index = 0; index < reached->count; index += 1) {
		uint32_t const node = reached->order[index];

		for (uint32_t edge = graph->starts[node]; edge < graph->starts[node + 1]; edge += 1) {
			reached_add(reached, graph->targets[edge]);
		}
	}
}

bool topological_find(struct reached * const reached, struct compact_graph const * const graph) {
	SCRATCH_OWNED(uint32_t, waiting_for, graph->count);
	reached->order = PyMem_RawMalloc(((size_t) graph->count + 1) * sizeof(uint32_t));

	if (waiting_for == NULL || reached->order == NULL) {
		return false;
	}

	for (uint32_t edge = 0; edge < graph->starts[graph->count]; edge += 1) {
		waiting_for[graph->targets[edge]] += 1;
	}

	for (uint32_t node = 0; node < graph->count; node += 1) {
		if (waiting_for[node] == 0) {
			reached->order[reached->count] = node;
			reached->count += 1;
		}
	}

	for (uint32_t index = 0; index < reached->count; index += 1) {
		uint32_t const node = reached->order[index];

		for (uint32_t edge = graph->starts[node]; edge < graph->starts[node + 1]; edge += 1) {
			waiting_for[graph->targets[edge]] -= 1;

			if (waiting_for[graph->targets[edge]] == 0) {
				reached->order[reached->count] = graph->targets[edge];
				reached->count += 1;
			}
		}
	}

	return true;
}
