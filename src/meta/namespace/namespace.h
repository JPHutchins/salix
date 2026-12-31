#pragma once

#include <Python.h>
#include <stdbool.h>

enum slot_name_owner { SLOT_NAME_NONE, SLOT_NAME_WEAKREF, SLOT_NAME_INSTANCE_DICT };

enum slot_name_owner slot_name_owner_of(PyObject * name);
PyObject * build_slots(PyObject * new_names, bool adds_weakref_slot);
int binding_belongs_to_body(
	PyObject * namespace,
	PyObject * name,
	PyObject * class_name,
	PyObject * * spelling
);
