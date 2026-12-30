#include <Python.h>

#include "components_on_nodes.h"
#include "measured.h"
#include "reachable_variants.h"
#include "snapshot.h"
#include "successors.h"

#define FUNCTION(name) \
	{ \
		.ml_name = #name, \
		.ml_meth = _PyCFunction_CAST(name), \
		.ml_flags = METH_FASTCALL, \
	}

static PyMethodDef methods[] = {
	FUNCTION(snapshot),
	FUNCTION(snapshot_fetched_ahead),
	FUNCTION(components_on_nodes),
	FUNCTION(components_by_numbering),
	FUNCTION(dominators_by_numbering),
	FUNCTION(topological_by_numbering),
	FUNCTION(breadth_first_by_numbering),
	FUNCTION(reachable_copied),
	FUNCTION(reachable_filled),
	FUNCTION(reachable_queued),
	FUNCTION(reachable_fetched_ahead),
	FUNCTION(reachable_numbered),
	FUNCTION(measured),
	{.ml_name = NULL},
};

static int execute(PyObject * const module) {
	return (successors_install() == RESULT_OK && snapshot_install(module) == RESULT_OK ? 0 : -1);
}

static PyModuleDef_Slot slots[] = {
	{.slot = Py_mod_exec, .value = (void *) execute},
#ifdef Py_GIL_DISABLED
	{.slot = Py_mod_gil, .value = Py_MOD_GIL_NOT_USED},
#endif
	{.slot = 0},
};

static PyModuleDef module = {
	PyModuleDef_HEAD_INIT,
	.m_name = "graph_algorithms",
	.m_methods = methods,
	.m_slots = slots,
};

PyMODINIT_FUNC PyInit_graph_algorithms(void) {
	return PyModuleDef_Init(&module);
}
