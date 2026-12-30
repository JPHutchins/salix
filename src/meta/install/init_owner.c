#include <Python.h>
#include <stdbool.h>

#include "install.h"
#include "../../fields/fields.h"
#include "../../owned.h"
#include "../../result.h"

static PyTypeObject * native_init_type(PyTypeObject * type);

bool init_drops_parameters(
	StructType const * const struct_class,
	PyTypeObject const * const constructing
) {
	return (
		constructing != NULL &&
		struct_class->struct_own_init &&
		struct_parameter_count(struct_class) > 0
	);
}

enum result dropped_parameters_error(
	StructType const * const struct_class,
	PyTypeObject const * const constructing
) {
	PyErr_Format(
		PyExc_TypeError,
		struct_class->struct_field_count > 0 ? (
			"a struct with fields cannot leave its construction to %.200s.__init__: "
			"it takes the constructor's arguments and the fields never receive them; "
			"define __init__ in Python and set the fields with set_field"
		) : (
			"a struct with an InitVar cannot leave its construction to %.200s.__init__: "
			"it takes the constructor's arguments and __post_init__ never receives them; "
			"define __init__ in Python"
		),
		constructing->tp_name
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

struct constructing constructing_type(PyTypeObject * const cls, PyObject * const mro) {
	for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(mro); ++i) {
		PyTypeObject * const entry = (PyTypeObject *) PyTuple_GET_ITEM(mro, i);
		enum init_owner const owner = base_init_owner(entry);

		if (owner == INIT_OWNER_NONE) {
			continue;
		}

		if ((entry->tp_flags & Py_TPFLAGS_HEAPTYPE) == 0) {
			return (struct constructing){
				.type = owner == INIT_OWNER_AUTHOR ? entry : NULL,
				.exception_family = (
					owner == INIT_OWNER_AUTHOR &&
					PyType_FastSubclass(entry, Py_TPFLAGS_BASE_EXC_SUBCLASS)
				),
			};
		}

		PyTypeObject * const native = native_init_type(entry);

		return (struct constructing){
			.type = native,
			.exception_family = (
				native != NULL &&
				PyType_FastSubclass(native, Py_TPFLAGS_BASE_EXC_SUBCLASS) &&
				PyType_IsSubtype(cls, native) &&
				!group_family_in_mro(cls) &&
				!runs_an_author_new(cls)
			),
		};
	}

	return (struct constructing){.type = NULL};
}

int runs_an_author_init(struct constructing const constructing, PyObject * const mro) {
	if (!constructing.exception_family) {
		return 0;
	}

	PY_OWNED(name, PyUnicode_FromString("__init__"));

	if (name == NULL) {
		return -1;
	}

	for (Py_ssize_t i = 0; i < PyTuple_GET_SIZE(mro); i += 1) {
		PY_OWNED(dict, struct_type_dict((PyTypeObject *) PyTuple_GET_ITEM(mro, i)));
		PY_OWNED(init_value, dict != NULL ? dict_value_ref(dict, name) : NULL);

		if (init_value == NULL && PyErr_Occurred()) {
			return -1;
		}

		if (init_value != NULL) {
			return (
				!Py_IS_TYPE(init_value, &PyWrapperDescr_Type) &&
				!typing_init_placeholder(init_value)
			);
		}
	}

	return 0;
}

bool extends_a_struct_left_to_an_author(
	struct constructing const constructing,
	PyObject * const mro
) {
	for (Py_ssize_t i = 1; i < PyTuple_GET_SIZE(mro); i += 1) {
		PyObject * const entry = PyTuple_GET_ITEM(mro, i);

		if (
			is_struct_class(entry) &&
			PyType_IsSubtype((PyTypeObject *) entry, constructing.type) &&
			((StructType *) entry)->struct_own_init &&
			!((StructType *) entry)->struct_family_owned
		) {
			return true;
		}
	}

	return false;
}

static PyTypeObject * native_init_type(PyTypeObject * const type) {
	PY_OWNED(init_value, Py_XNewRef(dict_get_string(type->tp_dict, "__init__")));

	if (init_value == NULL) {
		PyErr_Clear();

		return NULL;
	}

	return Py_IS_TYPE(init_value, &PyWrapperDescr_Type) ? PyDescr_TYPE(init_value) : NULL;
}

bool defines_own_init(
	StructType * const struct_class,
	PyObject * const mro,
	PyObject * const namespace
) {
	PyTypeObject * const type = &struct_class->heap_type.ht_type;

	if (type->tp_init == PyBaseObject_Type.tp_init) {
		return false;
	}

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

static char const borrowing_groups_source[] = {
#		embed "../../../tests/c/fixtures/install/borrowing_groups.py" suffix(, '\0')
};
#	endif

static PyTypeObject * constructed_by(PyObject * const owners, char const * const name) {
	PyTypeObject * const cls = (PyTypeObject *) testing_entry(owners, name);

	return constructing_type(cls, cls->tp_mro).type;
}

static bool owns_its_init(
	PyObject * const owners,
	char const * const name,
	PyObject * const namespace
) {
	StructType * const struct_class = (StructType *) testing_entry(owners, name);

	return defines_own_init(struct_class, struct_class->heap_type.ht_type.tp_mro, namespace);
}

static void test_a_body_init_owns_the_construction(void) {
	PyObject * const owners = testing_evaluate(owners_source);

	TEST_ASSERT_FALSE(owns_its_init(owners, "plain", NULL));
	TEST_ASSERT_TRUE(owns_its_init(owners, "authored", NULL));

	Py_DECREF(owners);
}

static void test_a_protocol_init_placeholder_owns_nothing(void) {
	PyObject * const owners = testing_evaluate(owners_source);

	TEST_ASSERT_FALSE(owns_its_init(owners, "protocol_placeholder", NULL));
	TEST_ASSERT_FALSE(owns_its_init(owners, "protocol_subclass", NULL));
	TEST_ASSERT_FALSE(
		((StructType *) testing_entry(owners, "protocol_placeholder"))->struct_own_init
	);
	TEST_ASSERT_FALSE(((StructType *) testing_entry(owners, "protocol_subclass"))->struct_own_init);

	Py_DECREF(owners);
}

static void test_the_class_body_answers_while_the_type_is_built(void) {
	PyObject * const owners = testing_evaluate(owners_source);

	TEST_ASSERT_FALSE(owns_its_init(owners, "raised", testing_entry(owners, "empty_namespace")));
	TEST_ASSERT_TRUE(owns_its_init(owners, "raised", testing_entry(owners, "authored_namespace")));

	Py_DECREF(owners);
}

static void test_an_exception_family_with_its_own_init_owns_the_construction(void) {
	PyObject * const owners = testing_evaluate(owners_source);

	TEST_ASSERT_EQUAL_PTR(PyExc_OSError, constructed_by(owners, "system_failure"));
	TEST_ASSERT_NULL(constructed_by(owners, "raised"));
	TEST_ASSERT_NULL(constructed_by(owners, "plain"));
	TEST_ASSERT_TRUE(((StructType *) testing_entry(owners, "system_failure"))->struct_family_owned);
	TEST_ASSERT_FALSE(((StructType *) testing_entry(owners, "raised"))->struct_family_owned);

	Py_DECREF(owners);
}

static void test_a_built_in_type_with_its_own_init_owns_the_construction(void) {
	PyObject * const owners = testing_evaluate(owners_source);

	TEST_ASSERT_EQUAL_PTR(&PyDict_Type, constructed_by(owners, "keyed"));
	TEST_ASSERT_EQUAL_PTR(testing_entry(owners, "deque"), constructed_by(owners, "queued"));
	TEST_ASSERT_NULL(constructed_by(owners, "authored_list"));
	TEST_ASSERT_FALSE(((StructType *) testing_entry(owners, "keyed"))->struct_family_owned);
	TEST_ASSERT_FALSE(((StructType *) testing_entry(owners, "queued"))->struct_family_owned);

	Py_DECREF(owners);
}

static void test_the_assigned_init_of_an_exception_owns_the_construction(void) {
	PyObject * const owners = testing_evaluate(owners_source);

	TEST_ASSERT_EQUAL_PTR(PyExc_OSError, constructed_by(owners, "reassigned"));
	TEST_ASSERT_EQUAL_PTR(PyExc_OSError, constructed_by(owners, "misfitted"));
	TEST_ASSERT_NULL(constructed_by(owners, "restored"));
	TEST_ASSERT_TRUE(((StructType *) testing_entry(owners, "reassigned"))->struct_family_owned);

	Py_DECREF(owners);
}

static void test_the_init_of_an_exception_owns_the_family_of_its_subclasses_only(void) {
	PyObject * const owners = testing_evaluate(owners_source);

	TEST_ASSERT_EQUAL_PTR(PyExc_OSError, constructed_by(owners, "foreign"));
	TEST_ASSERT_FALSE(((StructType *) testing_entry(owners, "foreign"))->struct_family_owned);
	TEST_ASSERT_NOT_NULL(constructed_by(owners, "raised_broadly"));
	TEST_ASSERT_TRUE(((StructType *) testing_entry(owners, "raised_broadly"))->struct_family_owned);
	TEST_ASSERT_FALSE(((StructType *) testing_entry(owners, "misfitted"))->struct_family_owned);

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

static void test_a_group_with_a_borrowed_init_owns_no_family(void) {
	PyObject * const borrowing = testing_evaluate(borrowing_groups_source);

	TEST_ASSERT_EQUAL_PTR(
		PyExc_BaseExceptionGroup,
		constructing_type((PyTypeObject *) borrowing, ((PyTypeObject *) borrowing)->tp_mro).type
	);
	TEST_ASSERT_FALSE(((StructType *) borrowing)->struct_family_owned);

	Py_DECREF(borrowing);
}
#	endif

void init_owner_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_a_body_init_owns_the_construction);
	RUN_TEST(test_a_protocol_init_placeholder_owns_nothing);
	RUN_TEST(test_the_class_body_answers_while_the_type_is_built);
	RUN_TEST(test_an_exception_family_with_its_own_init_owns_the_construction);
	RUN_TEST(test_a_built_in_type_with_its_own_init_owns_the_construction);
	RUN_TEST(test_the_assigned_init_of_an_exception_owns_the_construction);
	RUN_TEST(test_the_init_of_an_exception_owns_the_family_of_its_subclasses_only);
#	if PY_VERSION_HEX >= 0x030B0000
	RUN_TEST(test_a_group_family_is_found_in_the_mro);
	RUN_TEST(test_a_group_with_a_borrowed_init_owns_no_family);
#	endif
}

#endif
