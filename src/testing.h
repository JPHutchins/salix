#pragma once

#ifdef TESTING

#	include <Python.h>
#	include <unity.h>

PyObject * testing_evaluate(char const * source);
PyObject * testing_entry(PyObject * fixtures, char const * name);
PyObject * testing_fixture(char const * source, char const * name);
PyObject * testing_refuse_the_call(
	PyObject * callable,
	PyObject * const * arguments,
	size_t count,
	PyObject * keyword_names
);
PyObject * testing_two_field_instance(void);
PyObject * testing_frozen_empty_instance(void);

void class_tests(void);
void comparison_tests(void);
void construct_tests(void);
void copy_module_tests(void);
void copy_tests(void);
void count_by_tests(void);
void deepcopy_tests(void);
void exception_state_tests(void);
void exceptions_tests(void);
void explicit_fields_tests(void);
void fields_tests(void);
void flat_tuple_tests(void);
void forms_tests(void);
void group_by_tests(void);
void handoff_tests(void);
void hash_tests(void);
void init_owner_tests(void);
void meta_tests(void);
void mirror_tests(void);
void mixin_tests(void);
void mro_tests(void);
void options_tests(void);
void owned_tests(void);
void preorder_tests(void);
void reachable_tests(void);
void replace_tests(void);
void repr_tests(void);
void restore_tests(void);
void slots_tests(void);

#endif
