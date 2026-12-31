#include "getter.h"

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "arguments.h"
#include "construct/construct.h"
#include "introspection.h"
#include "owned.h"

#ifdef Py_GIL_DISABLED
enum { QUERIES_BEFORE_COPIES = 16, COPIES = 32 };
#endif

static PyObject * getter_new(PyObject * owner, PyObject * field);
static PyObject * getter_allocate(PyObject * owner, PyObject * field);
static struct field_lookup find_declared_field(StructType const * owner, PyObject * field);
static bool reads_slot(StructType const * owner, PyObject * field, Py_ssize_t index);
static PyObject * refused_non_field(StructType const * owner, PyObject * object);
static PyObject * Getter_vectorcall(
	PyObject * self,
	PyObject * const * arguments,
	size_t flagged_count,
	PyObject * keyword_names
);

#ifdef Py_GIL_DISABLED
static PyObject * getter_ref_before_copies(GetterObject * getter, unsigned long thread);
static struct getter_copy * publish_copies(GetterObject * getter);
static PyObject * copy_ref(
	GetterObject const * getter,
	struct getter_copy copies[static COPIES],
	unsigned long thread
);
static struct getter_copy * place_of(
	struct getter_copy copies[static COPIES],
	unsigned long thread
);
static bool claimed(struct getter_copy * place, unsigned long thread);
static PyObject * first_copy_ref(GetterObject const * getter, struct getter_copy * place);
static int visit_copies(GetterObject const * getter, visitproc visit, void * arg);
static void release_copies(GetterObject * getter);
#endif

PyObject * Struct_getter(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	return (
		refused_argument_count("getter", 2, count) ? NULL :
		getter_new(arguments[0], arguments[1])
	);
}

static PyObject * getter_new(PyObject * const owner, PyObject * const field) {
	if (!is_struct_class(owner)) {
		return refused_non_struct("getter() expects a struct class", owner);
	}

	if (refused_until_created((StructType const *) owner, "read the fields of")) {
		return NULL;
	}

	switch (find_declared_field((StructType const *) owner, field).tag) {
		case FIELD_LOOKUP_ERROR:
			return NULL;
		case FIELD_LOOKUP_MISSING:
			return refused_non_field((StructType const *) owner, field);
		case FIELD_LOOKUP_FOUND:
			break;
	}

	return getter_allocate(owner, field);
}

static PyObject * getter_allocate(PyObject * const owner, PyObject * const field) {
	GetterObject * const getter = PyObject_GC_New(GetterObject, &Getter_Type);

	if (getter == NULL) {
		return NULL;
	}

	getter->owner = (PyTypeObject *) Py_NewRef(owner);
	getter->field = (PyMemberDescrObject *) Py_NewRef(field);
	getter->vectorcall = Getter_vectorcall;
#ifdef Py_GIL_DISABLED
	getter->maker = PyThread_get_thread_ident();
	atomic_init(&getter->queries_of_other_threads, 0);
	atomic_init(&getter->copies, NULL);
#endif
	PyObject_GC_Track(getter);

	return (PyObject *) getter;
}

static struct field_lookup find_declared_field(
	StructType const * const owner,
	PyObject * const field
) {
	if (!Py_IS_TYPE(field, &PyMemberDescr_Type)) {
		return (struct field_lookup){.tag = FIELD_LOOKUP_MISSING};
	}

	struct field_lookup const named = find_field(owner, PyDescr_NAME(field));

	return (
		named.tag != FIELD_LOOKUP_FOUND || reads_slot(owner, field, named.index) ? named :
		(struct field_lookup){.tag = FIELD_LOOKUP_MISSING}
	);
}

static bool reads_slot(
	StructType const * const owner,
	PyObject * const field,
	Py_ssize_t const index
) {
	PY_OWNED(declared, type_lookup_ref((PyTypeObject *) owner, PyDescr_NAME(field)));

	return (
		declared == field &&
		PyType_IsSubtype((PyTypeObject *) owner, PyDescr_TYPE(field)) &&
		((PyMemberDescrObject *) field)->d_member->offset == owner->struct_slot_offsets[index]
	);
}

static PyObject * refused_non_field(StructType const * const owner, PyObject * const object) {
	if (Py_IS_TYPE(object, &PyMemberDescr_Type)) {
		PyErr_Format(
			PyExc_TypeError,
			"getter() expects a field of '%.200s', not %R",
			struct_type_name(owner),
			object
		);
	} else {
		PyErr_Format(
			PyExc_TypeError,
			"getter() expects a field of '%.200s', not %.200s",
			struct_type_name(owner),
			Py_TYPE(object)->tp_name
		);
	}

	return NULL;
}

PyObject * getter_refuses(GetterObject const * const getter, PyObject * const item) {
	PyErr_Format(
		PyExc_TypeError,
		"the getter of field '%U' of '%.200s' does not apply to a '%.200s' object",
		PyDescr_NAME(getter->field),
		getter->owner->tp_name,
		Py_TYPE(item)->tp_name
	);

	return NULL;
}

static PyObject * Getter_vectorcall(
	PyObject * const self,
	PyObject * const * const arguments,
	size_t const flagged_count,
	PyObject * const keyword_names
) {
	if (keyword_names != NULL && PyTuple_GET_SIZE(keyword_names) > 0) {
		PyErr_SetString(PyExc_TypeError, "a getter takes no keyword arguments");

		return NULL;
	}

	if (PyVectorcall_NARGS(flagged_count) != 1) {
		PyErr_Format(
			PyExc_TypeError,
			"a getter takes exactly one argument (%zd given)",
			PyVectorcall_NARGS(flagged_count)
		);

		return NULL;
	}

	return getter_read((GetterObject const *) self, arguments[0]);
}

#ifdef Py_GIL_DISABLED

PyObject * getter_shared_ref(GetterObject * const getter, unsigned long const thread) {
	struct getter_copy * const copies = atomic_load_explicit(&getter->copies, memory_order_acquire);

	return (
		copies != NULL ? copy_ref(getter, copies, thread) :
		getter_ref_before_copies(getter, thread)
	);
}

[[gnu::noinline]] static PyObject * getter_ref_before_copies(
	GetterObject * const getter,
	unsigned long const thread
) {
	struct getter_copy * const copies = (
		atomic_fetch_add_explicit(
			&getter->queries_of_other_threads,
			1,
			memory_order_relaxed
		) < QUERIES_BEFORE_COPIES ? NULL :
		publish_copies(getter)
	);

	return copies != NULL ? copy_ref(getter, copies, thread) : Py_NewRef(getter);
}

static struct getter_copy * publish_copies(GetterObject * const getter) {
	struct getter_copy * const copies = PyMem_Calloc(COPIES, sizeof(struct getter_copy));
	struct getter_copy * published_before = NULL;

	if (copies == NULL) {
		return NULL;
	}

	if (!atomic_compare_exchange_strong(&getter->copies, &published_before, copies)) {
		PyMem_Free(copies);

		return published_before;
	}

#	if PY_VERSION_HEX >= 0x030E0000
	PyUnstable_Object_EnableDeferredRefcount((PyObject *) getter);
#	endif

	return copies;
}

static PyObject * copy_ref(
	GetterObject const * const getter,
	struct getter_copy copies[static const COPIES],
	unsigned long const thread
) {
	struct getter_copy * const place = place_of(copies, thread);
	PyObject * const copy = published(&place->getter);

	return copy != NULL ? Py_NewRef(copy) : first_copy_ref(getter, place);
}

static struct getter_copy * place_of(
	struct getter_copy copies[static const COPIES],
	unsigned long const thread
) {
	uint64_t const spread = (thread * UINT64_C(0x9E3779B97F4A7C15)) >> 32;
	struct getter_copy * const first = &copies[spread % COPIES];
	struct getter_copy * const second = &copies[(spread + 1) % COPIES];

	return claimed(first, thread) || !claimed(second, thread) ? first : second;
}

static bool claimed(struct getter_copy * const place, unsigned long const thread) {
	unsigned long claimant = atomic_load_explicit(&place->thread, memory_order_relaxed);

	return (
		claimant == thread ||
		(claimant == 0 && atomic_compare_exchange_strong(&place->thread, &claimant, thread))
	);
}

[[gnu::noinline]] static PyObject * first_copy_ref(
	GetterObject const * const getter,
	struct getter_copy * const place
) {
	PY_OWNED(copy, getter_allocate((PyObject *) getter->owner, (PyObject *) getter->field));

	if (copy == NULL) {
		PyErr_Clear();

		return Py_NewRef(getter);
	}

	publish_if_first(&place->getter, copy);

	return Py_NewRef(published(&place->getter));
}

static int visit_copies(
	GetterObject const * const getter,
	visitproc const visit,
	void * const arg
) {
	struct getter_copy const * const copies = atomic_load(&getter->copies);

	for (Py_ssize_t index = 0; copies != NULL && index < COPIES; index += 1) {
		Py_VISIT(published(&copies[index].getter));
	}

	return 0;
}

static void release_copies(GetterObject * const getter) {
	struct getter_copy * const copies = atomic_load(&getter->copies);

	for (Py_ssize_t index = 0; copies != NULL && index < COPIES; index += 1) {
		unpublish(&copies[index].getter);
	}

	PyMem_Free(copies);
}

#endif

static int Getter_traverse(PyObject * const self, visitproc const visit, void * const arg) {
	Py_VISIT(((GetterObject *) self)->owner);
	Py_VISIT(((GetterObject *) self)->field);

#ifdef Py_GIL_DISABLED
	return visit_copies((GetterObject const *) self, visit, arg);
#else
	return 0;
#endif
}

static void Getter_dealloc(PyObject * const self) {
	PyObject_GC_UnTrack(self);
#ifdef Py_GIL_DISABLED
	release_copies((GetterObject *) self);
#endif
	Py_DECREF(((GetterObject *) self)->owner);
	Py_DECREF(((GetterObject *) self)->field);
	Py_TYPE(self)->tp_free(self);
}

static PyObject * Getter_copy(PyObject * const self, PyObject * const memo) {
	return Py_NewRef(self);
}

static PyObject * Getter_module(PyObject * const self, void * const closure) {
	return PyUnicode_FromString("salix");
}

static PyMethodDef Getter_methods[] = {
	{.ml_name = "__copy__", .ml_meth = Getter_copy, .ml_flags = METH_NOARGS},
	{.ml_name = "__deepcopy__", .ml_meth = Getter_copy, .ml_flags = METH_O},
	{.ml_name = "__class_getitem__", .ml_meth = Py_GenericAlias, .ml_flags = METH_O | METH_CLASS},
	{.ml_name = NULL},
};

static PyGetSetDef Getter_attributes[] = {
	{.name = "__module__", .get = Getter_module},
	{.name = NULL},
};

PyTypeObject Getter_Type = {
	PyVarObject_HEAD_INIT(NULL, 0)
	.tp_name = "salix.Getter",
	.tp_basicsize = sizeof(GetterObject),
	.tp_flags = (
		Py_TPFLAGS_DEFAULT |
		Py_TPFLAGS_HAVE_GC |
		Py_TPFLAGS_HAVE_VECTORCALL |
		Py_TPFLAGS_DISALLOW_INSTANTIATION
	),
	.tp_dealloc = Getter_dealloc,
	.tp_traverse = Getter_traverse,
	.tp_call = PyVectorcall_Call,
	.tp_vectorcall_offset = offsetof(GetterObject, vectorcall),
	.tp_methods = Getter_methods,
	.tp_getset = Getter_attributes,
};

enum result getter_install(PyObject * const module) {
	return (
		(
			PyType_Ready(&Getter_Type) < 0 ||
			PyModule_AddObjectRef(module, "Getter", (PyObject *) &Getter_Type) < 0
		) ? RESULT_ERROR :
		RESULT_OK
	);
}
