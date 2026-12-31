#pragma once

#include "../meta.h"
#include "../mixin.h"
#include "../owned.h"
#include "../result.h"

PyObject * Struct_copy(PyObject * self, PyObject * noargs);
PyObject * Struct_reduce_ex(PyObject * self, PyObject * protocol);
PyObject * Struct_setstate(PyObject * self, PyObject * state);
PyObject * Struct_get_signature(PyObject * self, void * closure);
PyObject * co_base_override(PyObject * self, PyObject * name);
int copies_through_reduce(StructType * type);
enum result pickle_cache_fill(struct salix_state * state);
enum result copy_cache_fill(struct salix_state * state);
PyObject * copy_cached_build(enum copy_cached kind);
PyObject * registered_copier(struct salix_state * state, PyObject * imported, PyTypeObject * cls);
PyObject * borrowed_copy_module(struct salix_state * state);
void copy_module_forget(struct salix_state * state);
PyObject * Struct_deepcopy(PyObject * self, PyObject * memo);
PyObject * fresh_deepcopy(struct salix_state * state, PyObject * deepcopy, PyObject * value);
PyObject * copy_reduction(PyObject * self, PyObject * copier);
PyObject * copy_dispatch_prologue(
	PyObject * self,
	enum copy_cached hook,
	PyObject * argument,
	bool dispatch_truthy,
	PyObject * * imported,
	PyObject * * copier
);
PyObject * copy_delegate(
	PyObject * self,
	PyObject * argument,
	PyObject * memo,
	enum copy_cached hook,
	char const * uncopyable,
	bool dispatch_truthy
);
PyObject * copy_reconstruct(
	PyObject * self,
	PyObject * reduced,
	PyObject * copy_module,
	PyObject * memo
);
PyObject * interned_copy(StructType const * type);
bool python_itself_assigns(PyObject * self, PyObject * name);

extern _Atomic (bool) copy_module_changed;

static inline PyObject * borrowed_while_copy_is_unchanged(
	struct salix_state const * const state,
	_Atomic (PyObject *) const * const known
) {
	if (
		PY_VERSION_HEX >= 0x030C0000 &&
		published(known) != NULL &&
		!atomic_load_explicit(&copy_module_changed, memory_order_acquire) &&
		PyModule_CheckExact(published(&state->copy_module))
	) {
		return published(known);
	}

	return NULL;
}
