#pragma once

#include <Python.h>
#include <stdatomic.h>

#include "result.h"
#include "types.h"

#ifdef Py_GIL_DISABLED
struct getter_copy {
	_Atomic (unsigned long) thread;
	_Atomic (PyObject *) getter;
};
#endif

typedef struct {
	PyObject_HEAD
	PyTypeObject * owner;
	PyMemberDescrObject * field;
	vectorcallfunc vectorcall;
#ifdef Py_GIL_DISABLED
	unsigned long maker;
	_Atomic (unsigned) queries_of_other_threads;
	_Atomic (struct getter_copy *) copies;
#endif
} GetterObject;

extern PyTypeObject Getter_Type;

enum result getter_install(PyObject * module);
PyObject * Struct_getter(PyObject * module, PyObject * const * arguments, Py_ssize_t count);
PyObject * getter_refuses(GetterObject const * getter, PyObject * item);

#ifdef Py_GIL_DISABLED
PyObject * getter_shared_ref(GetterObject * getter, unsigned long thread);
static inline PyObject * getter_ref_for_query(GetterObject * getter);
#endif

static inline PyObject * getter_read(GetterObject const * getter, PyObject * item);
static inline PyObject * member_ref(PyMemberDef * member, PyObject * item);

static inline PyObject * function_ref_for_query(PyObject * const function) {
#ifdef Py_GIL_DISABLED
	if (Py_IS_TYPE(function, &Getter_Type)) {
		return getter_ref_for_query((GetterObject *) function);
	}
#endif

	return Py_NewRef(function);
}

#ifdef Py_GIL_DISABLED
static inline PyObject * getter_ref_for_query(GetterObject * const getter) {
	unsigned long const thread = PyThread_get_thread_ident();

	return (
		getter->maker == thread && atomic_load_explicit(
			&getter->copies,
			memory_order_relaxed
		) == NULL ? Py_NewRef(getter) :
		getter_shared_ref(getter, thread)
	);
}
#endif

static inline PyObject * read_or_call(PyObject * const function, PyObject * const item) {
	return (
		Py_IS_TYPE(function, &Getter_Type) ? getter_read((GetterObject const *) function, item) :
		PyObject_CallOneArg(function, item)
	);
}

static inline PyObject * getter_read(GetterObject const * const getter, PyObject * const item) {
	return (
		PyObject_TypeCheck(item, getter->owner) ? member_ref(getter->field->d_member, item) :
		getter_refuses(getter, item)
	);
}

static inline PyObject * member_ref(PyMemberDef * const member, PyObject * const item) {
#ifndef Py_GIL_DISABLED
	PyObject * const value = *(PyObject * *) ((char *) item + member->offset);

	if (value != NULL) {
		return Py_NewRef(value);
	}
#endif

	return PyMember_GetOne((char const *) item, member);
}
