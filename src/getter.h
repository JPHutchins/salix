#pragma once

#include <Python.h>

#include "result.h"
#include "types.h"

typedef struct {
	PyObject_HEAD
	PyTypeObject * owner;
	PyMemberDescrObject * field;
	vectorcallfunc vectorcall;
} GetterObject;

extern PyTypeObject Getter_Type;

enum result getter_install(PyObject * module);
PyObject * Struct_getter(PyObject * module, PyObject * const * arguments, Py_ssize_t count);
PyObject * getter_refuses(GetterObject const * getter, PyObject * item);

static inline PyObject * getter_read(GetterObject const * getter, PyObject * item);
static inline PyObject * member_ref(PyMemberDef * member, PyObject * item);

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
