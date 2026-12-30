#pragma once

#include <Python.h>
#include <stdbool.h>
#include <stdint.h>

#include "numbering.h"
#include "result.h"

struct compact_graph {
	uint32_t count;
	uint32_t * starts;
	uint32_t * targets;
};

#define COMPACT_GRAPH_OWNED(name) \
	__attribute__((cleanup(compact_graph_release))) struct compact_graph name = {}

enum result compact_graph_build(
	struct compact_graph * graph,
	struct numbering * numbering,
	PyObject * successors,
	PyObject * roots,
	bool fetches_ahead
);
void compact_graph_release(struct compact_graph * graph);
