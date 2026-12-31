#include <Python.h>
#include <unity.h>

#include "../../src/testing.h"

PyMODINIT_FUNC PyInit_salix(void);

void setUp(void) {}

void tearDown(void) {
	if (PyErr_Occurred() != NULL) {
		PyErr_Print();
		TEST_FAIL_MESSAGE("the test left an exception set");
	}
}

int main(void) {
	if (PyImport_AppendInittab("salix", PyInit_salix) < 0) {
		return 1;
	}

	Py_Initialize();

	UNITY_BEGIN();

	class_tests();
	comparison_tests();
	construct_tests();
	copy_module_tests();
	copy_tests();
	count_by_tests();
	deepcopy_tests();
	exception_state_tests();
	exceptions_tests();
	explicit_fields_tests();
	fields_tests();
	flat_tuple_tests();
	forms_tests();
	group_by_tests();
	handoff_tests();
	hash_tests();
	init_owner_tests();
	meta_tests();
	mirror_tests();
	mixin_tests();
	mro_tests();
	options_tests();
	owned_tests();
	preorder_tests();
	reachable_tests();
	replace_tests();
	repr_tests();
	restore_tests();
	slots_tests();

	int const failures = UNITY_END();

	Py_Finalize();

	return failures;
}
