#include <Python.h>

#include "mixin.h"
#include "../owned.h"
#include "../result.h"
#include "../types.h"

static void watch_copy_module(struct salix_state * state, PyObject * copy_module);
static void unwatch_copy_module(struct salix_state * state);

PyObject * registered_copier(
	struct salix_state * const state,
	PyObject * const imported,
	PyTypeObject * const cls
) {
	PyObject * const known = (
		state != NULL ? borrowed_while_copy_is_unchanged(state, &state->copy_dispatch_table) :
		NULL
	);

	if (known != NULL) {
		return dict_value_ref(known, (PyObject *) cls);
	}

	PyObject * const copy_module = state != NULL ? borrowed_copy_module(state) : imported;
	PY_OWNED(
		table,
		(
			copy_module == NULL ? NULL :
			state != NULL ? PyObject_GetAttr(
				copy_module,
				state->copy_cache[COPY_DISPATCH_TABLE_NAME]
			) :
			PyObject_GetAttrString(copy_module, "dispatch_table")
		)
	);

	return (
		table == NULL ? NULL :
		PyDict_CheckExact(table) ? dict_value_ref(table, (PyObject *) cls) :
		PyObject_CallMethod(table, "get", "O", cls)
	);
}

PyObject * borrowed_copy_module(struct salix_state * const state) {
	if (published(&state->copy_module) == NULL) {
		PY_OWNED(imported, PyImport_ImportModule("copy"));

		if (imported == NULL) {
			return NULL;
		}

		if (publish_if_first(&state->copy_module, imported)) {
			watch_copy_module(state, imported);
		}
	}

	return published(&state->copy_module);
}

void copy_module_forget(struct salix_state * const state) {
	unwatch_copy_module(state);
	unpublish(&state->copy_deepcopy);
	unpublish(&state->copy_dispatch_table);
	unpublish(&state->copy_module);
}

_Atomic (bool) copy_module_changed = false;

#if PY_VERSION_HEX >= 0x030C0000
enum { NO_WATCHER = -1 };

static int notice_a_change(
	PyDict_WatchEvent const event,
	PyObject * const namespace,
	PyObject * const key,
	PyObject * const value
) {
	if (
		key == NULL ||
		!PyUnicode_CheckExact(key) ||
		PyUnicode_CompareWithASCIIString(key, "dispatch_table") == 0 ||
		PyUnicode_CompareWithASCIIString(key, "deepcopy") == 0
	) {
		atomic_store_explicit(&copy_module_changed, true, memory_order_release);
	}

	return 0;
}

static void watch_copy_module(struct salix_state * const state, PyObject * const copy_module) {
	state->copy_watcher = (
		(
			PyModule_CheckExact(copy_module) &&
			!atomic_load_explicit(&copy_module_changed, memory_order_acquire)
		) ? PyDict_AddWatcher(notice_a_change) :
		NO_WATCHER
	);

	if (state->copy_watcher == NO_WATCHER) {
		PyErr_Clear();

		return;
	}

	PyObject * const namespace = PyModule_GetDict(copy_module);

	STRUCT_BEGIN_CRITICAL_SECTION(namespace);
	PyDict_Watch(state->copy_watcher, namespace);
	STRUCT_END_CRITICAL_SECTION();

	PY_OWNED(table, dict_value_ref(namespace, state->copy_cache[COPY_DISPATCH_TABLE_NAME]));
	PY_OWNED(
		deepcopy,
		table != NULL ? dict_value_ref(namespace, state->copy_cache[COPY_DEEPCOPY_NAME]) : NULL
	);
	PY_OWNED(copyreg, deepcopy != NULL ? PyImport_ImportModule("copyreg") : NULL);
	PY_OWNED(registry, copyreg != NULL ? PyObject_GetAttrString(copyreg, "dispatch_table") : NULL);

	if (
		registry != NULL &&
		table == registry &&
		PyDict_CheckExact(table) &&
		PyFunction_Check(deepcopy) &&
		PyFunction_GET_GLOBALS(deepcopy) == namespace
	) {
		publish_if_first(&state->copy_dispatch_table, table);
		publish_if_first(&state->copy_deepcopy, deepcopy);
	} else {
		unwatch_copy_module(state);
	}

	PyErr_Clear();
}

static void unwatch_copy_module(struct salix_state * const state) {
	PyObject * const copy_module = published(&state->copy_module);

	if (copy_module == NULL || state->copy_watcher == NO_WATCHER) {
		return;
	}

	STRUCT_BEGIN_CRITICAL_SECTION(PyModule_GetDict(copy_module));
	PyDict_Unwatch(state->copy_watcher, PyModule_GetDict(copy_module));
	STRUCT_END_CRITICAL_SECTION();

	if (PyDict_ClearWatcher(state->copy_watcher) < 0) {
		PyErr_Clear();
	}

	state->copy_watcher = NO_WATCHER;
}
#else
static void watch_copy_module(struct salix_state * const state, PyObject * const copy_module) {}

static void unwatch_copy_module(struct salix_state * const state) {}
#endif

enum result copy_cache_fill(struct salix_state * const state) {
	for (enum copy_cached kind = 0; kind < COPY_CACHED_COUNT; kind += 1) {
		Py_XSETREF(state->copy_cache[kind], copy_cached_build(kind));

		if (state->copy_cache[kind] == NULL) {
			return RESULT_ERROR;
		}
	}

	return RESULT_OK;
}

PyObject * copy_cached_build(enum copy_cached const kind) {
	static char const * const names[] = {
		[COPY_SHALLOW_HOOK_NAME] = "__copy__",
		[COPY_DEEP_HOOK_NAME] = "__deepcopy__",
		[COPY_DEEPCOPY_NAME] = "deepcopy",
		[COPY_DISPATCH_TABLE_NAME] = "dispatch_table",
	};

	return PyUnicode_InternFromString(names[kind]);
}

#ifdef TESTING

#	include "../testing.h"

static void test_a_known_entry_is_used_until_the_copy_module_changes(void) {
	PyObject * const source = testing_two_field_instance();
	struct salix_state * const state = struct_type_of(source)->struct_state;
	PyObject * const copy_module = PyImport_ImportModule("copy");
	PyObject * const deepcopy = PyObject_GetAttrString(copy_module, "deepcopy");

	TEST_ASSERT_EQUAL_PTR(copy_module, borrowed_copy_module(state));
	TEST_ASSERT_EQUAL_INT(0, PyObject_SetAttrString(copy_module, "unrelated", Py_None));

#	if PY_VERSION_HEX >= 0x030C0000
	TEST_ASSERT_EQUAL_PTR(deepcopy, borrowed_while_copy_is_unchanged(state, &state->copy_deepcopy));
#	endif

	TEST_ASSERT_EQUAL_INT(0, PyObject_SetAttrString(copy_module, "deepcopy", Py_None));
	TEST_ASSERT_NULL(borrowed_while_copy_is_unchanged(state, &state->copy_deepcopy));
	TEST_ASSERT_EQUAL_INT(0, PyObject_SetAttrString(copy_module, "deepcopy", deepcopy));
	TEST_ASSERT_NULL(borrowed_while_copy_is_unchanged(state, &state->copy_deepcopy));

	atomic_store_explicit(&copy_module_changed, false, memory_order_release);

	TEST_ASSERT_EQUAL_INT(0, PyObject_DelAttrString(copy_module, "unrelated"));

	Py_DECREF(deepcopy);
	Py_DECREF(copy_module);
	Py_DECREF(source);
}

void copy_module_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_a_known_entry_is_used_until_the_copy_module_changes);
}

#endif
