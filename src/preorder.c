#include "preorder.h"

#include <stdbool.h>

#include "arguments.h"
#include "getter.h"
#include "owned.h"

enum { FIRST_LEVEL_CAPACITY = 8 };

struct level {
	PyObject * parent;
	PyObject * items;
	Py_ssize_t next;
};

typedef struct {
	PyObject_HEAD
	PyObject * children;
	PyObject * root;
	PyObject * latest;
	struct level * levels;
	Py_ssize_t size;
	Py_ssize_t capacity;
	int running;
} PreorderObject;

static PyTypeObject Preorder_Type;

static PyObject * preorder(PyObject * children, PyObject * root);
static PyObject * take_next(PreorderObject * walk);
static enum result open_level(PreorderObject * walk);
static bool is_empty(PyObject * found);
static PyObject * children_of(PyObject * children, PyObject * item);
static PyObject * call_within_the_recursion_limit(PyObject * function, PyObject * item);
static enum result append_level(PreorderObject * walk, PyObject * parent, PyObject * found);
static enum result reserve_level(PreorderObject * walk);
static PyObject * take_from_levels(PreorderObject * walk);
static PyObject * take_from_level(struct level * level);
static PyObject * take_from_tuple(struct level * level);
static PyObject * take_from_list(struct level * level);
static PyObject * take_from_iterator(PyObject * iterator);
static void drop_last_level(PreorderObject * walk);
static void release_all(PreorderObject * walk);
static void replace_stop_iteration(void);
static PyObject * take_exception(void);
static bool started_running(PreorderObject * walk);
static void stop_running(PreorderObject * walk);

PyObject * Struct_preorder(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	return (
		refused_argument_count("preorder", 2, count) ? NULL :
		preorder(arguments[0], arguments[1])
	);
}

static PyObject * preorder(PyObject * const children, PyObject * const root) {
	PreorderObject * const walk = PyObject_GC_New(PreorderObject, &Preorder_Type);

	if (walk == NULL) {
		return NULL;
	}

	walk->children = function_ref_for_query(children);
	walk->root = Py_NewRef(root);
	walk->latest = NULL;
	walk->levels = NULL;
	walk->size = 0;
	walk->capacity = 0;
	walk->running = 0;
	PyObject_GC_Track(walk);

	return (PyObject *) walk;
}

static PyObject * Preorder_next(PyObject * const self) {
	PreorderObject * const walk = (PreorderObject *) self;

	if (!started_running(walk)) {
		PyErr_SetString(PyExc_ValueError, "preorder already executing");

		return NULL;
	}

	PY_OWNED(held, Py_NewRef(self));
	PyObject * const item = take_next(walk);

	if (item == NULL) {
		release_all(walk);
		replace_stop_iteration();
	}

	stop_running(walk);

	return item;
}

static PyObject * take_next(PreorderObject * const walk) {
	PyObject * const item = (
		walk->root != NULL ? py_move(&walk->root) :
		open_level(walk) == RESULT_OK ? take_from_levels(walk) :
		NULL
	);

	walk->latest = Py_XNewRef(item);

	return item;
}

static enum result open_level(PreorderObject * const walk) {
	PY_OWNED(latest, py_move(&walk->latest));

	if (latest == NULL) {
		return RESULT_OK;
	}

	PY_OWNED(found, children_of(walk->children, latest));

	return (
		found == NULL ? RESULT_ERROR :
		is_empty(found) ? RESULT_OK :
		append_level(walk, latest, found)
	);
}

static bool is_empty(PyObject * const found) {
	return (
		PyTuple_CheckExact(found) ? PyTuple_GET_SIZE(found) == 0 :
		PyList_CheckExact(found) && PyList_GET_SIZE(found) == 0
	);
}

static PyObject * children_of(PyObject * const children, PyObject * const item) {
	return (
		Py_IS_TYPE(
			children,
			&Getter_Type
		) || PyFunction_Check(children) ? read_or_call(children, item) :
		call_within_the_recursion_limit(children, item)
	);
}

static PyObject * call_within_the_recursion_limit(
	PyObject * const function,
	PyObject * const item
) {
	if (Py_EnterRecursiveCall(" while walking a tree") != 0) {
		return NULL;
	}

	PyObject * const found = PyObject_CallOneArg(function, item);

	Py_LeaveRecursiveCall();

	return found;
}

static enum result append_level(
	PreorderObject * const walk,
	PyObject * const parent,
	PyObject * const found
) {
	PY_OWNED(
		items,
		PyTuple_CheckExact(found) || PyList_CheckExact(found) ? Py_NewRef(found) :
		PyObject_GetIter(found)
	);

	if (items == NULL || PyErr_CheckSignals() != 0 || reserve_level(walk) != RESULT_OK) {
		return RESULT_ERROR;
	}

	walk->levels[walk->size] = (struct level){
		.parent = Py_NewRef(parent),
		.items = Py_NewRef(items),
	};
	walk->size += 1;

	return RESULT_OK;
}

static enum result reserve_level(PreorderObject * const walk) {
	if (walk->size < walk->capacity) {
		return RESULT_OK;
	}

	Py_ssize_t const capacity = Py_MAX(FIRST_LEVEL_CAPACITY, 2 * walk->capacity);
	struct level * levels = walk->levels;
	PyMem_Resize(levels, struct level, capacity);

	if (levels == NULL) {
		PyErr_NoMemory();

		return RESULT_ERROR;
	}

	walk->levels = levels;
	walk->capacity = capacity;

	return RESULT_OK;
}

static PyObject * take_from_levels(PreorderObject * const walk) {
	while (walk->size > 0) {
		PyObject * const item = take_from_level(&walk->levels[walk->size - 1]);

		if (item != NULL || PyErr_Occurred() != NULL) {
			return item;
		}

		drop_last_level(walk);
	}

	return NULL;
}

static PyObject * take_from_level(struct level * const level) {
	return (
		PyTuple_CheckExact(level->items) ? take_from_tuple(level) :
		PyList_CheckExact(level->items) ? take_from_list(level) :
		take_from_iterator(level->items)
	);
}

static PyObject * take_from_tuple(struct level * const level) {
	if (level->next >= PyTuple_GET_SIZE(level->items)) {
		return NULL;
	}

	level->next += 1;

	return Py_NewRef(PyTuple_GET_ITEM(level->items, level->next - 1));
}

static PyObject * take_from_list(struct level * const level) {
	if (level->next >= PyList_GET_SIZE(level->items)) {
		return NULL;
	}

	level->next += 1;

#ifdef Py_GIL_DISABLED
	PyObject * const item = PyList_GetItemRef(level->items, level->next - 1);

	if (item == NULL) {
		PyErr_Clear();
	}

	return item;
#else
	return Py_NewRef(PyList_GET_ITEM(level->items, level->next - 1));
#endif
}

static PyObject * take_from_iterator(PyObject * const iterator) {
	if (Py_EnterRecursiveCall(" while walking a tree") != 0) {
		return NULL;
	}

	PyObject * const item = PyIter_Next(iterator);

	Py_LeaveRecursiveCall();

	return item;
}

static void drop_last_level(PreorderObject * const walk) {
	walk->size -= 1;
	PY_OWNED(parent, walk->levels[walk->size].parent);
	PY_OWNED(items, walk->levels[walk->size].items);
}

static void release_all(PreorderObject * const walk) {
	while (walk->size > 0) {
		drop_last_level(walk);
	}

	PyMem_Free(walk->levels);
	walk->levels = NULL;
	walk->capacity = 0;
	Py_CLEAR(walk->latest);
	Py_CLEAR(walk->root);
	Py_CLEAR(walk->children);
}

static void replace_stop_iteration(void) {
	if (PyErr_Occurred() == NULL || !PyErr_ExceptionMatches(PyExc_StopIteration)) {
		return;
	}

	PY_OWNED(stop_iteration, take_exception());
	PyErr_SetString(PyExc_RuntimeError, "preorder raised StopIteration");
	PY_OWNED(error, take_exception());

	PyException_SetContext(error, Py_NewRef(stop_iteration));
	PyException_SetCause(error, Py_NewRef(stop_iteration));
	PyErr_Restore(Py_NewRef(Py_TYPE(error)), Py_NewRef(error), NULL);
}

static PyObject * take_exception(void) {
	PY_MOVABLE(type, NULL);
	PY_MOVABLE(exception, NULL);
	PY_MOVABLE(traceback, NULL);

	PyErr_Fetch(&type, &exception, &traceback);
	PyErr_NormalizeException(&type, &exception, &traceback);

	if (traceback != NULL) {
		PyException_SetTraceback(exception, traceback);
	}

	return py_move(&exception);
}

static bool started_running(PreorderObject * const walk) {
#ifdef Py_GIL_DISABLED
	return _Py_atomic_exchange_int(&walk->running, 1) == 0;
#else
	bool const was_running = walk->running != 0;
	walk->running = 1;

	return !was_running;
#endif
}

static void stop_running(PreorderObject * const walk) {
#ifdef Py_GIL_DISABLED
	_Py_atomic_store_int_release(&walk->running, 0);
#else
	walk->running = 0;
#endif
}

static int Preorder_traverse(PyObject * const self, visitproc const visit, void * const arg) {
	PreorderObject const * const walk = (PreorderObject const *) self;

	Py_VISIT(walk->children);
	Py_VISIT(walk->root);
	Py_VISIT(walk->latest);

	for (Py_ssize_t index = 0; index < walk->size; index += 1) {
		Py_VISIT(walk->levels[index].parent);
		Py_VISIT(walk->levels[index].items);
	}

	return 0;
}

static int Preorder_clear(PyObject * const self) {
	release_all((PreorderObject *) self);

	return 0;
}

static void Preorder_dealloc(PyObject * const self) {
	PyObject_GC_UnTrack(self);
	Py_TRASHCAN_BEGIN(self, Preorder_dealloc)
	release_all((PreorderObject *) self);
	Py_TYPE(self)->tp_free(self);
	Py_TRASHCAN_END
}

static PyTypeObject Preorder_Type = {
	PyVarObject_HEAD_INIT(NULL, 0)
	.tp_name = "salix._Preorder",
	.tp_basicsize = sizeof(PreorderObject),
	.tp_flags = Py_TPFLAGS_DEFAULT | Py_TPFLAGS_HAVE_GC | Py_TPFLAGS_DISALLOW_INSTANTIATION,
	.tp_dealloc = Preorder_dealloc,
	.tp_traverse = Preorder_traverse,
	.tp_clear = Preorder_clear,
	.tp_iter = PyObject_SelfIter,
	.tp_iternext = Preorder_next,
};

enum result preorder_install(void) {
	return PyType_Ready(&Preorder_Type) < 0 ? RESULT_ERROR : RESULT_OK;
}

#ifdef TESTING

#	include "testing.h"

static char const nodes_source[] = {
#	embed "../tests/c/fixtures/preorder/nodes.py" suffix(, '\0')
};

static void test_preorder_reads_the_field_of_a_getter_without_a_call(void) {
	PY_OWNED(fixtures, testing_evaluate(nodes_source));
	PyObject * const children = testing_entry(fixtures, "children");

	((GetterObject *) children)->vectorcall = testing_refuse_the_call;

	TEST_ASSERT_NULL(PyObject_CallOneArg(children, testing_entry(fixtures, "root")));
	TEST_ASSERT_TRUE(PyErr_ExceptionMatches(PyExc_AssertionError));
	PyErr_Clear();

	PY_OWNED(walk, preorder(children, testing_entry(fixtures, "root")));
	PY_OWNED(walked, PyObject_CallOneArg(testing_entry(fixtures, "take"), walk));

	TEST_ASSERT_NOT_NULL(walked);
	TEST_ASSERT_EQUAL_INT(
		1,
		PyObject_RichCompareBool(walked, testing_entry(fixtures, "walked"), Py_EQ)
	);
}

void preorder_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_preorder_reads_the_field_of_a_getter_without_a_call);
}

#endif
