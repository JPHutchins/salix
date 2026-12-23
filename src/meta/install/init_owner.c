#include <Python.h>
#include <stdbool.h>

#include "install.h"
#include "../../fields/fields.h"
#include "../../owned.h"
#include "../../result.h"

enum result refuse_dropped_fields(
	StructType const * const struct_class,
	PyTypeObject const * const exception
) {
	if (
		exception == NULL ||
		!struct_class->struct_own_init ||
		struct_class->struct_field_count == 0
	) {
		return RESULT_OK;
	}

	PyErr_Format(
		PyExc_TypeError,
		"a struct with fields cannot extend %.200s without an __init__ of its own: "
		"%.200s takes the constructor's arguments and the fields never receive them; "
		"define __init__ and set the fields with set_field",
		exception->tp_name,
		exception->tp_name
	);

	return RESULT_ERROR;
}

enum init_owner { INIT_OWNER_NONE, INIT_OWNER_AUTHOR, INIT_OWNER_FIELD_CONSTRUCTOR };

static enum init_owner static_exception_owner(PyTypeObject * const base) {
	if (base->tp_init == PyBaseObject_Type.tp_init) {
		return INIT_OWNER_NONE;
	}

	PyTypeObject * const base_exception = (PyTypeObject *) PyExc_BaseException;
	bool const args_only_init = (base->tp_init == NULL || base->tp_init == base_exception->tp_init);
	bool const group_new =
#if PY_VERSION_HEX >= 0x030B0000
		PyExc_BaseExceptionGroup != NULL &&
		base->tp_new == ((PyTypeObject *) PyExc_BaseExceptionGroup)->tp_new
#else
		false
#endif
		;

	return (args_only_init || group_new) ? INIT_OWNER_FIELD_CONSTRUCTOR : INIT_OWNER_AUTHOR;
}

static bool typing_init_placeholder(PyObject * const init_value) {
	PY_OWNED(placeholder, module_attribute("typing", "_no_init_or_replace_init"));

	if (placeholder == NULL) {
		PyErr_Clear();
	}

	return placeholder == init_value;
}

static enum init_owner base_init_owner(PyTypeObject * const base) {
	PyObject * const dict = base->tp_dict;

	if (dict == NULL) {
		if (PyType_FastSubclass(base, Py_TPFLAGS_BASE_EXC_SUBCLASS)) {
			return static_exception_owner(base);
		}

		if (base->tp_init != PyBaseObject_Type.tp_init) {
			return INIT_OWNER_AUTHOR;
		}

		return INIT_OWNER_NONE;
	}

	if (base->tp_init == PyBaseObject_Type.tp_init) {
		return INIT_OWNER_NONE;
	}

	PY_OWNED(init_value, Py_XNewRef(dict_get_string(dict, "__init__")));

	if (init_value == NULL) {
		if (PyErr_Occurred()) {
			PyErr_Clear();

			return INIT_OWNER_AUTHOR;
		}

		if ((base->tp_flags & Py_TPFLAGS_HEAPTYPE) != 0) {
			return INIT_OWNER_NONE;
		}

		return (
			PyType_FastSubclass(base, Py_TPFLAGS_BASE_EXC_SUBCLASS) ? INIT_OWNER_NONE :
			INIT_OWNER_AUTHOR
		);
	}

	if (typing_init_placeholder(init_value)) {
		return INIT_OWNER_NONE;
	}

	if (PyType_FastSubclass(base, Py_TPFLAGS_BASE_EXC_SUBCLASS)) {
		return (
			(base->tp_flags & Py_TPFLAGS_HEAPTYPE) != 0 ? INIT_OWNER_AUTHOR :
			static_exception_owner(base)
		);
	}

	return INIT_OWNER_AUTHOR;
}

static enum init_owner namespace_init_owner(PyTypeObject * const type, PyObject * const namespace) {
	int const present = dict_has_string(namespace, "__init__");

	if (present < 0) {
		PyErr_Clear();

		return INIT_OWNER_AUTHOR;
	}

	return present == 1 ? INIT_OWNER_AUTHOR : INIT_OWNER_NONE;
}

bool group_family_in_mro(PyTypeObject * const cls) {
#if PY_VERSION_HEX >= 0x030B0000
	PyObject * const mro = cls->tp_mro;

	for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(mro); ++i) {
		if (
			PyExc_BaseExceptionGroup != NULL &&
			(PyTypeObject *) PyTuple_GET_ITEM(mro, i) == (PyTypeObject *) PyExc_BaseExceptionGroup
		) {
			return true;
		}
	}
#endif

	return false;
}

PyTypeObject * constructing_exception(PyTypeObject * const cls) {
	PyObject * const mro = cls->tp_mro;

	for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(mro); ++i) {
		PyTypeObject * const entry = (PyTypeObject *) PyTuple_GET_ITEM(mro, i);
		enum init_owner const owner = base_init_owner(entry);

		if (owner == INIT_OWNER_NONE) {
			continue;
		}

		return (
			(
				(entry->tp_flags & Py_TPFLAGS_HEAPTYPE) == 0 &&
				PyType_FastSubclass(entry, Py_TPFLAGS_BASE_EXC_SUBCLASS) &&
				owner == INIT_OWNER_AUTHOR
			) ? entry :
			NULL
		);
	}

	return NULL;
}

bool defines_own_init(StructType * const struct_class, PyObject * const namespace) {
	PyTypeObject * const type = &struct_class->heap_type.ht_type;

	if (type->tp_init == PyBaseObject_Type.tp_init) {
		return false;
	}

	PyObject * const mro = type->tp_mro;

	for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(mro); ++i) {
		PyTypeObject * const entry = (PyTypeObject *) PyTuple_GET_ITEM(mro, i);
		enum init_owner const owner = (
			i == 0 && namespace != NULL ? namespace_init_owner(entry, namespace) :
			base_init_owner(entry)
		);

		if (owner != INIT_OWNER_NONE) {
			return owner == INIT_OWNER_AUTHOR;
		}
	}

	return false;
}

#ifdef TESTING

#	include "../../testing.h"

static char const owners_source[] = {
#	embed "../../../tests/c/fixtures/install/owners.py" suffix(, '\0')
};

#	if PY_VERSION_HEX >= 0x030B0000
static char const groups_source[] = {
#		embed "../../../tests/c/fixtures/install/groups.py" suffix(, '\0')
};
#	endif

static void test_a_body_init_owns_the_construction(void) {
	PyObject * const owners = testing_evaluate(owners_source);

	TEST_ASSERT_FALSE(defines_own_init((StructType *) testing_entry(owners, "plain"), NULL));
	TEST_ASSERT_TRUE(defines_own_init((StructType *) testing_entry(owners, "authored"), NULL));

	Py_DECREF(owners);
}

static void test_a_protocol_init_placeholder_owns_nothing(void) {
	PyObject * const owners = testing_evaluate(owners_source);

	TEST_ASSERT_FALSE(
		defines_own_init((StructType *) testing_entry(owners, "protocol_placeholder"), NULL)
	);
	TEST_ASSERT_FALSE(
		defines_own_init((StructType *) testing_entry(owners, "protocol_subclass"), NULL)
	);
	TEST_ASSERT_FALSE(
		((StructType *) testing_entry(owners, "protocol_placeholder"))->struct_own_init
	);
	TEST_ASSERT_FALSE(((StructType *) testing_entry(owners, "protocol_subclass"))->struct_own_init);

	Py_DECREF(owners);
}

static void test_the_class_body_answers_while_the_type_is_built(void) {
	PyObject * const owners = testing_evaluate(owners_source);

	TEST_ASSERT_FALSE(
		defines_own_init(
			(StructType *) testing_entry(owners, "raised"),
			testing_entry(owners, "empty_namespace")
		)
	);
	TEST_ASSERT_TRUE(
		defines_own_init(
			(StructType *) testing_entry(owners, "raised"),
			testing_entry(owners, "authored_namespace")
		)
	);

	Py_DECREF(owners);
}

static void test_an_exception_family_with_its_own_init_owns_the_construction(void) {
	PyObject * const owners = testing_evaluate(owners_source);

	TEST_ASSERT_EQUAL_PTR(
		PyExc_OSError,
		constructing_exception((PyTypeObject *) testing_entry(owners, "system_failure"))
	);
	TEST_ASSERT_NULL(constructing_exception((PyTypeObject *) testing_entry(owners, "raised")));
	TEST_ASSERT_NULL(constructing_exception((PyTypeObject *) testing_entry(owners, "plain")));
	TEST_ASSERT_TRUE(((StructType *) testing_entry(owners, "system_failure"))->struct_family_owned);
	TEST_ASSERT_FALSE(((StructType *) testing_entry(owners, "raised"))->struct_family_owned);

	Py_DECREF(owners);
}

#	if PY_VERSION_HEX >= 0x030B0000
static void test_a_group_family_is_found_in_the_mro(void) {
	PyObject * const owners = testing_evaluate(owners_source);
	PyObject * const grouped = testing_evaluate(groups_source);

	TEST_ASSERT_TRUE(group_family_in_mro((PyTypeObject *) grouped));
	TEST_ASSERT_TRUE(((StructType *) grouped)->struct_group_family);
	TEST_ASSERT_FALSE(group_family_in_mro((PyTypeObject *) testing_entry(owners, "raised")));

	Py_DECREF(grouped);
	Py_DECREF(owners);
}
#	endif

void init_owner_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_a_body_init_owns_the_construction);
	RUN_TEST(test_a_protocol_init_placeholder_owns_nothing);
	RUN_TEST(test_the_class_body_answers_while_the_type_is_built);
	RUN_TEST(test_an_exception_family_with_its_own_init_owns_the_construction);
#	if PY_VERSION_HEX >= 0x030B0000
	RUN_TEST(test_a_group_family_is_found_in_the_mro);
#	endif
}

#endif
