#include "compact.h"

#include <stdbool.h>

#include "numbers.h"
#include "owned.h"
#include "successors.h"
#include "visit.h"

struct build {
	struct successors successors;
	struct numbering * numbering;
	struct numbers * starts;
	struct numbers * targets;
	bool fetches_ahead;
};

static bool add_next_edges(struct build const * build);
static void fetch_ahead(struct build const * build);
static PyObject * node_ahead(struct build const * build, size_t ahead);
static enum result start_next_edges(struct build const * build);
static enum result add_root(void * numbering, PyObject * item);
static enum result add_edge(void * build, PyObject * item);

enum result compact_graph_build(
	struct compact_graph * const graph,
	struct numbering * const numbering,
	PyObject * const successors,
	PyObject * const roots,
	bool const fetches_ahead
) {
	PY_OWNED(held_successors, Py_NewRef(successors));
	PY_OWNED(held_roots, Py_NewRef(roots));
	NUMBERS_OWNED(starts);
	NUMBERS_OWNED(targets);
	struct build build = {
		.successors = successors_from(held_successors),
		.numbering = numbering,
		.starts = &starts,
		.targets = &targets,
		.fetches_ahead = fetches_ahead && successors_from(held_successors).is_getter,
	};

	if (visit_all(held_roots, add_root, numbering) != RESULT_OK) {
		return RESULT_ERROR;
	}

	while (starts.size < (size_t) numbering->nodes.size && add_next_edges(&build)) {
	}

	if (PyErr_Occurred() != NULL || start_next_edges(&build) != RESULT_OK) {
		return RESULT_ERROR;
	}

	*graph = (struct compact_graph){
		.count = (uint32_t) numbering->nodes.size,
		.starts = numbers_into_items(&starts),
		.targets = numbers_into_items(&targets),
	};

	return RESULT_OK;
}

void compact_graph_release(struct compact_graph * const graph) {
	PyMem_RawFree(graph->starts);
	PyMem_RawFree(graph->targets);
}

static bool add_next_edges(struct build const * const build) {
	if (
		build->fetches_ahead &&
		build->starts->size + NODES_AHEAD < (size_t) build->numbering->nodes.size
	) {
		fetch_ahead(build);
	}

	PY_OWNED(
		found,
		successors_of(
			&build->successors,
			numbering_node(build->numbering, (uint32_t) build->starts->size)
		)
	);

	return (
		found != NULL &&
		start_next_edges(build) == RESULT_OK &&
		visit_all(found, add_edge, (void *) build) == RESULT_OK
	);
}

static void fetch_ahead(struct build const * const build) {
	__builtin_prefetch(node_ahead(build, NODES_AHEAD));
	__builtin_prefetch(borrowed_edges(&build->successors, node_ahead(build, EDGES_AHEAD)));

	PyObject * const edges = borrowed_edges(&build->successors, node_ahead(build, TARGETS_AHEAD));

	for (
		Py_ssize_t index = 0;
		edges != NULL && PyTuple_CheckExact(edges) && index < PyTuple_GET_SIZE(edges);
		index += 1
	) {
		__builtin_prefetch(PyTuple_GET_ITEM(edges, index), 1);
		table_fetch(&build->numbering->by_address, (uintptr_t) PyTuple_GET_ITEM(edges, index));
	}
}

static PyObject * node_ahead(struct build const * const build, size_t const ahead) {
	return numbering_node(build->numbering, (uint32_t) (build->starts->size + ahead));
}

static enum result start_next_edges(struct build const * const build) {
	if (build->targets->size >= NO_NUMBER) {
		PyErr_SetString(PyExc_OverflowError, "too many edges");

		return RESULT_ERROR;
	}

	return numbers_append(build->starts, (uint32_t) build->targets->size);
}

static enum result add_root(void * const numbering, PyObject * const item) {
	return numbering_add(numbering, item).tag == NUMBERED_ERROR ? RESULT_ERROR : RESULT_OK;
}

static enum result add_edge(void * const context, PyObject * const item) {
	struct build const * const build = context;
	struct numbered const target = numbering_add(build->numbering, item);

	return (
		target.tag == NUMBERED_ERROR ? RESULT_ERROR :
		numbers_append(build->targets, target.number)
	);
}
