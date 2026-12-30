#include "reachable_variants.h"

#include <stdbool.h>

#include "buffer.h"
#include "numbering.h"
#include "owned.h"
#include "successors.h"
#include "visit.h"

struct walk {
	struct successors successors;
	PyObject * seen;
	struct buffer * waiting;
	Py_ssize_t next;
};

typedef bool (* step)(struct walk * walk);

static PyObject * walked_into_a_copy(PyObject * const * arguments, step step);
static bool walk_all(PyObject * const * arguments, PyObject * seen, step step);
static bool follow_last(struct walk * walk);
static bool follow_first(struct walk * walk);
static bool follow_first_and_fetch(struct walk * walk);
static void fetch_ahead(struct walk const * walk);
static PyObject * edges_ahead(struct walk const * walk, Py_ssize_t ahead);
static PyObject * node_ahead(struct walk const * walk, Py_ssize_t ahead);
static enum result add_if_new(void * walk, PyObject * item);
static enum result number_if_new(void * numbering, PyObject * item);

PyObject * reachable_copied(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	return walked_into_a_copy(arguments, follow_last);
}

PyObject * reachable_filled(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	PY_MOVABLE(seen, PyFrozenSet_New(NULL));

	return seen != NULL && walk_all(arguments, seen, follow_last) ? py_move(&seen) : NULL;
}

PyObject * reachable_queued(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	return walked_into_a_copy(arguments, follow_first);
}

PyObject * reachable_fetched_ahead(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	return walked_into_a_copy(arguments, follow_first_and_fetch);
}

PyObject * reachable_numbered(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	NUMBERING_OWNED(numbering);
	struct successors const successors = successors_from(arguments[0]);
	enum result result = visit_all(arguments[1], number_if_new, &numbering);

	for (uint32_t number = 0; result == RESULT_OK && number < numbering.nodes.size; number += 1) {
		PY_OWNED(found, successors_of(&successors, numbering_node(&numbering, number)));
		result = found == NULL ? RESULT_ERROR : visit_all(found, number_if_new, &numbering);
	}

	PY_OWNED(nodes, result == RESULT_OK ? buffer_into_tuple(&numbering.nodes) : NULL);

	return nodes == NULL ? NULL : PyFrozenSet_New(nodes);
}

static PyObject * walked_into_a_copy(PyObject * const * const arguments, step const step) {
	PY_OWNED(seen, PySet_New(NULL));

	return seen != NULL && walk_all(arguments, seen, step) ? PyFrozenSet_New(seen) : NULL;
}

static bool walk_all(PyObject * const * const arguments, PyObject * const seen, step const step) {
	BUFFER_OWNED(waiting);
	struct walk walk = {
		.successors = successors_from(arguments[0]),
		.seen = seen,
		.waiting = &waiting,
	};

	if (visit_all(arguments[1], add_if_new, &walk) != RESULT_OK) {
		return false;
	}

	while (walk.next < waiting.size && step(&walk)) {
	}

	return PyErr_Occurred() == NULL;
}

static bool follow_last(struct walk * const walk) {
	PY_OWNED(item, buffer_take_last(walk->waiting));
	PY_OWNED(found, successors_of(&walk->successors, item));

	return found != NULL && visit_all(found, add_if_new, walk) == RESULT_OK;
}

static bool follow_first(struct walk * const walk) {
	PY_OWNED(found, successors_of(&walk->successors, node_ahead(walk, 0)));
	walk->next += 1;

	return found != NULL && visit_all(found, add_if_new, walk) == RESULT_OK;
}

static bool follow_first_and_fetch(struct walk * const walk) {
	fetch_ahead(walk);

	return follow_first(walk);
}

static void fetch_ahead(struct walk const * const walk) {
	if (!walk->successors.is_getter || walk->next + NODES_AHEAD >= walk->waiting->size) {
		return;
	}

	__builtin_prefetch(node_ahead(walk, NODES_AHEAD));
	__builtin_prefetch(edges_ahead(walk, EDGES_AHEAD));

	PyObject * const edges = edges_ahead(walk, TARGETS_AHEAD);

	for (
		Py_ssize_t index = 0;
		edges != NULL && PyTuple_CheckExact(edges) && index < PyTuple_GET_SIZE(edges);
		index += 1
	) {
		__builtin_prefetch(PyTuple_GET_ITEM(edges, index));
	}
}

static PyObject * edges_ahead(struct walk const * const walk, Py_ssize_t const ahead) {
	return borrowed_edges(&walk->successors, node_ahead(walk, ahead));
}

static PyObject * node_ahead(struct walk const * const walk, Py_ssize_t const ahead) {
	return buffer_references(walk->waiting)[walk->next + ahead].object;
}

static enum result add_if_new(void * const context, PyObject * const item) {
	struct walk const * const walk = context;
	Py_ssize_t const size_before = PySet_GET_SIZE(walk->seen);

	return (
		PySet_Add(walk->seen, item) < 0 ? RESULT_ERROR :
		PySet_GET_SIZE(walk->seen) > size_before ? buffer_append(walk->waiting, item) :
		RESULT_OK
	);
}

static enum result number_if_new(void * const numbering, PyObject * const item) {
	return numbering_add(numbering, item).tag == NUMBERED_ERROR ? RESULT_ERROR : RESULT_OK;
}
