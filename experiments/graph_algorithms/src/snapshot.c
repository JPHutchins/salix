#include "snapshot.h"

#include "arguments.h"
#include "owned.h"
#include "results.h"
#include "visit.h"

typedef struct {
	PyObject_HEAD
	PyObject * nodes;
	struct table by_address;
	struct table by_equality;
	struct compact_graph graph;
} SnapshotObject;

struct query {
	SnapshotObject const * snapshot;
	struct reached * reached;
};

static PyTypeObject Snapshot_Type;

static PyObject * snapshot_new(PyObject * successors, PyObject * roots, bool fetches_ahead);
static PyObject * snapshot_of(struct numbering * numbering, struct compact_graph * graph);
static enum result reach(
	SnapshotObject const * snapshot,
	struct reached * reached,
	PyObject * roots
);
static enum result add_root(void * query, PyObject * item);
static struct numbered node_number(SnapshotObject const * snapshot, PyObject * item);
static PyObject * const * snapshot_nodes(SnapshotObject const * snapshot);

PyObject * snapshot(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	return (
		refused_argument_count("snapshot", 2, count) ? NULL :
		snapshot_new(arguments[0], arguments[1], false)
	);
}

PyObject * snapshot_fetched_ahead(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	return (
		refused_argument_count("snapshot_fetched_ahead", 2, count) ? NULL :
		snapshot_new(arguments[0], arguments[1], true)
	);
}

PyObject * components_by_numbering(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	NUMBERING_OWNED(numbering);
	COMPACT_GRAPH_OWNED(graph);

	return (
		(
			refused_argument_count("components_by_numbering", 2, count) ||
			compact_graph_build(&graph, &numbering, arguments[0], arguments[1], false) != RESULT_OK
		) ? NULL :
		components_of_graph(&graph, &buffer_references(&numbering.nodes)->object)
	);
}

PyObject * dominators_by_numbering(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	NUMBERING_OWNED(numbering);
	COMPACT_GRAPH_OWNED(graph);

	if (refused_argument_count("dominators_by_numbering", 2, count)) {
		return NULL;
	}

	PY_OWNED(roots, PyTuple_Pack(1, arguments[1]));

	return (
		(
			roots == NULL ||
			compact_graph_build(&graph, &numbering, arguments[0], roots, false) != RESULT_OK
		) ? NULL :
		dominators_of_graph(&graph, &buffer_references(&numbering.nodes)->object, 0)
	);
}

PyObject * topological_by_numbering(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	NUMBERING_OWNED(numbering);
	COMPACT_GRAPH_OWNED(graph);

	return (
		(
			refused_argument_count("topological_by_numbering", 2, count) ||
			compact_graph_build(&graph, &numbering, arguments[0], arguments[1], false) != RESULT_OK
		) ? NULL :
		topological_of_graph(&graph, &buffer_references(&numbering.nodes)->object)
	);
}

PyObject * breadth_first_by_numbering(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	NUMBERING_OWNED(numbering);
	COMPACT_GRAPH_OWNED(graph);

	return (
		(
			refused_argument_count("breadth_first_by_numbering", 2, count) ||
			compact_graph_build(&graph, &numbering, arguments[0], arguments[1], false) != RESULT_OK
		) ? NULL :
		buffer_into_tuple(&numbering.nodes)
	);
}

static PyObject * snapshot_new(
	PyObject * const successors,
	PyObject * const roots,
	bool const fetches_ahead
) {
	NUMBERING_OWNED(numbering);
	COMPACT_GRAPH_OWNED(graph);

	return (
		compact_graph_build(
			&graph,
			&numbering,
			successors,
			roots,
			fetches_ahead
		) != RESULT_OK ? NULL :
		snapshot_of(&numbering, &graph)
	);
}

static PyObject * snapshot_of(
	struct numbering * const numbering,
	struct compact_graph * const graph
) {
	PY_OWNED(nodes, buffer_into_tuple(&numbering->nodes));
	SnapshotObject * const snapshot = (
		nodes == NULL ? NULL :
		PyObject_GC_New(SnapshotObject, &Snapshot_Type)
	);

	if (snapshot == NULL) {
		return NULL;
	}

	snapshot->nodes = Py_NewRef(nodes);
	snapshot->by_address = numbering->by_address;
	snapshot->by_equality = numbering->by_equality;
	snapshot->graph = *graph;
	numbering->by_address = (struct table){};
	numbering->by_equality = (struct table){};
	*graph = (struct compact_graph){};
	PyObject_GC_Track(snapshot);

	return (PyObject *) snapshot;
}

static PyObject * Snapshot_reachable(PyObject * const self, PyObject * const roots) {
	REACHED_OWNED(reached);

	if (reach((SnapshotObject const *) self, &reached, roots) != RESULT_OK) {
		return NULL;
	}

	PY_OWNED(
		nodes,
		nodes_of(
			snapshot_nodes((SnapshotObject const *) self),
			reached.order,
			reached.count
		)
	);

	return nodes == NULL ? NULL : PyFrozenSet_New(nodes);
}

static PyObject * Snapshot_breadth_first(PyObject * const self, PyObject * const roots) {
	REACHED_OWNED(reached);

	return (
		reach((SnapshotObject const *) self, &reached, roots) != RESULT_OK ? NULL :
		nodes_of(snapshot_nodes((SnapshotObject const *) self), reached.order, reached.count)
	);
}

static PyObject * Snapshot_reachable_count(PyObject * const self, PyObject * const roots) {
	REACHED_OWNED(reached);

	return (
		reach((SnapshotObject const *) self, &reached, roots) != RESULT_OK ? NULL :
		PyLong_FromUnsignedLong(reached.count)
	);
}

static PyObject * Snapshot_components(PyObject * const self, PyObject * const ignored) {
	return components_of_graph(
		&((SnapshotObject const *) self)->graph,
		snapshot_nodes((SnapshotObject const *) self)
	);
}

static PyObject * Snapshot_component_count(PyObject * const self, PyObject * const ignored) {
	COMPONENTS_OWNED(components);

	return (
		components_find(
			&components,
			&((SnapshotObject const *) self)->graph
		) ? PyLong_FromUnsignedLong(components.count) :
		PyErr_NoMemory()
	);
}

static PyObject * Snapshot_dominators(PyObject * const self, PyObject * const root) {
	struct numbered const number = node_number((SnapshotObject const *) self, root);

	return (
		number.tag != NUMBERED_KNOWN ? NULL :
		dominators_of_graph(
			&((SnapshotObject const *) self)->graph,
			snapshot_nodes((SnapshotObject const *) self),
			number.number
		)
	);
}

static PyObject * Snapshot_dominated_count(PyObject * const self, PyObject * const root) {
	DOMINATORS_OWNED(dominators);
	struct numbered const number = node_number((SnapshotObject const *) self, root);

	return (
		number.tag != NUMBERED_KNOWN ? NULL :
		dominators_find(
			&dominators,
			&((SnapshotObject const *) self)->graph,
			number.number
		) ? PyLong_FromUnsignedLong(dominators.count) :
		PyErr_NoMemory()
	);
}

static PyObject * Snapshot_topological(PyObject * const self, PyObject * const ignored) {
	return topological_of_graph(
		&((SnapshotObject const *) self)->graph,
		snapshot_nodes((SnapshotObject const *) self)
	);
}

static PyObject * Snapshot_topological_count(PyObject * const self, PyObject * const ignored) {
	REACHED_OWNED(order);

	return (
		topological_find(
			&order,
			&((SnapshotObject const *) self)->graph
		) ? PyLong_FromUnsignedLong(order.count) :
		PyErr_NoMemory()
	);
}

static PyObject * Snapshot_sizeof(PyObject * const self, PyObject * const ignored) {
	SnapshotObject const * const snapshot = (SnapshotObject const *) self;

	return PyLong_FromSize_t(
		sizeof(SnapshotObject) +
		(snapshot->by_address.capacity + snapshot->by_equality.capacity) * sizeof(struct slot) +
		(
			(size_t) snapshot->graph.count +
			1 +
			snapshot->graph.starts[snapshot->graph.count]
		) * sizeof(uint32_t)
	);
}

static enum result reach(
	SnapshotObject const * const snapshot,
	struct reached * const reached,
	PyObject * const roots
) {
	if (!reached_reserve(reached, &snapshot->graph)) {
		PyErr_NoMemory();

		return RESULT_ERROR;
	}

	struct query query = {.snapshot = snapshot, .reached = reached};

	if (visit_all(roots, add_root, &query) != RESULT_OK) {
		return RESULT_ERROR;
	}

	reached_walk(reached, &snapshot->graph);

	return RESULT_OK;
}

static enum result add_root(void * const context, PyObject * const item) {
	struct query const * const query = context;
	struct numbered const number = node_number(query->snapshot, item);

	if (number.tag != NUMBERED_KNOWN) {
		return RESULT_ERROR;
	}

	reached_add(query->reached, number.number);

	return RESULT_OK;
}

static struct numbered node_number(SnapshotObject const * const snapshot, PyObject * const item) {
	struct numbered const number = numbering_find(
		&snapshot->by_address,
		&snapshot->by_equality,
		snapshot_nodes(snapshot),
		item
	);

	if (number.tag == NUMBERED_NEW) {
		PyErr_SetObject(PyExc_KeyError, item);
	}

	return number;
}

static PyObject * const * snapshot_nodes(SnapshotObject const * const snapshot) {
	return &PyTuple_GET_ITEM(snapshot->nodes, 0);
}

static PyObject * Snapshot_nodes(PyObject * const self, void * const closure) {
	return Py_NewRef(((SnapshotObject const *) self)->nodes);
}

static int Snapshot_traverse(PyObject * const self, visitproc const visit, void * const arg) {
	Py_VISIT(((SnapshotObject *) self)->nodes);

	return 0;
}

static int Snapshot_clear(PyObject * const self) {
	return 0;
}

static void Snapshot_dealloc(PyObject * const self) {
	SnapshotObject * const snapshot = (SnapshotObject *) self;
	PyObject_GC_UnTrack(self);
	Py_DECREF(snapshot->nodes);
	table_release(&snapshot->by_address);
	table_release(&snapshot->by_equality);
	compact_graph_release(&snapshot->graph);
	Py_TYPE(self)->tp_free(self);
}

static PyMethodDef Snapshot_methods[] = {
	{.ml_name = "reachable", .ml_meth = Snapshot_reachable, .ml_flags = METH_O},
	{.ml_name = "breadth_first", .ml_meth = Snapshot_breadth_first, .ml_flags = METH_O},
	{.ml_name = "reachable_count", .ml_meth = Snapshot_reachable_count, .ml_flags = METH_O},
	{.ml_name = "components", .ml_meth = Snapshot_components, .ml_flags = METH_NOARGS},
	{.ml_name = "component_count", .ml_meth = Snapshot_component_count, .ml_flags = METH_NOARGS},
	{.ml_name = "dominators", .ml_meth = Snapshot_dominators, .ml_flags = METH_O},
	{.ml_name = "dominated_count", .ml_meth = Snapshot_dominated_count, .ml_flags = METH_O},
	{.ml_name = "topological", .ml_meth = Snapshot_topological, .ml_flags = METH_NOARGS},
	{
		.ml_name = "topological_count",
		.ml_meth = Snapshot_topological_count,
		.ml_flags = METH_NOARGS,
	},
	{.ml_name = "__sizeof__", .ml_meth = Snapshot_sizeof, .ml_flags = METH_NOARGS},
	{.ml_name = NULL},
};

static PyGetSetDef Snapshot_attributes[] = {
	{.name = "nodes", .get = Snapshot_nodes},
	{.name = NULL},
};

static PyTypeObject Snapshot_Type = {
	PyVarObject_HEAD_INIT(NULL, 0)
	.tp_name = "graph_algorithms.Snapshot",
	.tp_basicsize = sizeof(SnapshotObject),
	.tp_flags = Py_TPFLAGS_DEFAULT | Py_TPFLAGS_HAVE_GC | Py_TPFLAGS_DISALLOW_INSTANTIATION,
	.tp_dealloc = Snapshot_dealloc,
	.tp_traverse = Snapshot_traverse,
	.tp_clear = Snapshot_clear,
	.tp_methods = Snapshot_methods,
	.tp_getset = Snapshot_attributes,
};

enum result snapshot_install(PyObject * const module) {
	return (
		(
			PyType_Ready(&Snapshot_Type) < 0 ||
			PyModule_AddObjectRef(module, "Snapshot", (PyObject *) &Snapshot_Type) < 0
		) ? RESULT_ERROR :
		RESULT_OK
	);
}
