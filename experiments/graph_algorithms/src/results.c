#include "results.h"

#include "owned.h"

static PyObject * component_tuples(struct components const * components, PyObject * const * nodes);
static PyObject * dominator_dict(struct dominators const * dominators, PyObject * const * nodes);

PyObject * components_of_graph(
	struct compact_graph const * const graph,
	PyObject * const * const nodes
) {
	COMPONENTS_OWNED(components);
	bool found;

	Py_BEGIN_ALLOW_THREADS
	found = components_find(&components, graph);
	Py_END_ALLOW_THREADS return found ? component_tuples(&components, nodes) : PyErr_NoMemory();
}

PyObject * dominators_of_graph(
	struct compact_graph const * const graph,
	PyObject * const * const nodes,
	uint32_t const root
) {
	DOMINATORS_OWNED(dominators);
	bool found;

	Py_BEGIN_ALLOW_THREADS
	found = dominators_find(&dominators, graph, root);
	Py_END_ALLOW_THREADS return found ? dominator_dict(&dominators, nodes) : PyErr_NoMemory();
}

PyObject * topological_of_graph(
	struct compact_graph const * const graph,
	PyObject * const * const nodes
) {
	REACHED_OWNED(order);
	bool found;

	Py_BEGIN_ALLOW_THREADS
	found = topological_find(&order, graph);
	Py_END_ALLOW_THREADS

	if (!found) {
		return PyErr_NoMemory();
	}

	if (order.count < graph->count) {
		PyErr_SetString(PyExc_ValueError, "the graph has a cycle");

		return NULL;
	}

	return nodes_of(nodes, order.order, order.count);
}

PyObject * nodes_of(
	PyObject * const * const nodes,
	uint32_t const * const numbers,
	uint32_t const count
) {
	PyObject * const tuple = PyTuple_New(count);

	for (uint32_t index = 0; tuple != NULL && index < count; index += 1) {
		PyTuple_SET_ITEM(tuple, index, Py_NewRef(nodes[numbers[index]]));
	}

	return tuple;
}

static PyObject * component_tuples(
	struct components const * const components,
	PyObject * const * const nodes
) {
	PY_MOVABLE(tuples, PyTuple_New(components->count));

	for (uint32_t index = 0; tuples != NULL && index < components->count; index += 1) {
		uint32_t const start = index == 0 ? 0 : components->ends[index - 1];
		PyObject * const members = nodes_of(
			nodes,
			&components->members[start],
			components->ends[index] - start
		);

		if (members == NULL) {
			return NULL;
		}

		PyTuple_SET_ITEM(tuples, index, members);
	}

	return py_move(&tuples);
}

static PyObject * dominator_dict(
	struct dominators const * const dominators,
	PyObject * const * const nodes
) {
	PY_MOVABLE(dict, PyDict_New());

	for (uint32_t index = 0; dict != NULL && index < dominators->count; index += 1) {
		if (
			PyDict_SetItem(
				dict,
				nodes[dominators->order[index]],
				nodes[dominators->order[dominators->dominator[index]]]
			) < 0
		) {
			return NULL;
		}
	}

	return py_move(&dict);
}
