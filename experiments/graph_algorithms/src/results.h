#pragma once

#include <Python.h>

#include "algorithms.h"

PyObject * components_of_graph(struct compact_graph const * graph, PyObject * const * nodes);
PyObject * dominators_of_graph(
	struct compact_graph const * graph,
	PyObject * const * nodes,
	uint32_t root
);
PyObject * topological_of_graph(struct compact_graph const * graph, PyObject * const * nodes);
PyObject * nodes_of(PyObject * const * nodes, uint32_t const * numbers, uint32_t count);
