#include <Python.h>
#include <limits.h>

#include "hash.h"
#include "locked_storage.h"
#include "owned.h"
#include "types.h"

enum : Py_hash_t {
	HASH_ERR = -1,
	HASH_IN_PLACE_OF_ERR = 1546275796,
};

enum { HASH_IS_64_BITS = sizeof(Py_uhash_t) == sizeof(uint64_t) };

enum : Py_uhash_t {
	XXH_PRIME_1 = HASH_IS_64_BITS ? 11400714785074694791ULL : 2654435761UL,
	XXH_PRIME_2 = HASH_IS_64_BITS ? 14029467366897019727ULL : 2246822519UL,
	XXH_PRIME_5 = HASH_IS_64_BITS ? 2870177450012600261ULL : 374761393UL,
};

enum { XXH_ROTATION = HASH_IS_64_BITS ? 31 : 13 };

enum : Py_uhash_t { TUPLE_LENGTH_MASK = XXH_PRIME_5 ^ 3527539UL };

static Py_hash_t hash_as_tuple_of_fields(StructType const * type, PyObject * self);
static inline struct owned_references field_values_ref(
	StructType const * type,
	PyObject * self,
	PyObject * on_the_stack[static REFERENCES_KEPT_ON_THE_STACK]
);
static inline Py_hash_t hash_as_tuple(struct owned_references const * values);
static inline Py_hash_t hash_of(PyObject * value);
static inline Py_uhash_t rotate_left(Py_uhash_t bits);

Py_hash_t Struct_hash(PyObject * const self) {
	if (!is_struct(self)) {
		PyErr_Format(PyExc_TypeError, "unhashable type: '%.200s'", Py_TYPE(self)->tp_name);

		return HASH_ERR;
	}

	if (Py_EnterRecursiveCall(" while hashing a struct") != 0) {
		return HASH_ERR;
	}

	Py_hash_t const hash = hash_as_tuple_of_fields(struct_type_of(self), self);

	Py_LeaveRecursiveCall();

	return hash;
}

static Py_hash_t hash_as_tuple_of_fields(StructType const * const type, PyObject * const self) {
	PyObject * on_the_stack[REFERENCES_KEPT_ON_THE_STACK];
	PY_OWNED_REFERENCES(values, field_values_ref(type, self, on_the_stack));

	return values.items != NULL ? hash_as_tuple(&values) : HASH_ERR;
}

static inline struct owned_references field_values_ref(
	StructType const * const type,
	PyObject * const self,
	PyObject * on_the_stack[static const REFERENCES_KEPT_ON_THE_STACK]
) {
	PyObject * * const items = references_allocate(type->struct_field_count, on_the_stack);

	if (items == NULL) {
		PyErr_NoMemory();

		return (struct owned_references){.items = NULL, .count = 0};
	}

	struct_slots_ref_into(type, self, items, Py_None);

	return (struct owned_references){.items = items, .count = type->struct_field_count};
}

static inline Py_hash_t hash_as_tuple(struct owned_references const * const values) {
	Py_uhash_t accumulated = XXH_PRIME_5;

	for (Py_ssize_t i = 0; i < values->count; i += 1) {
		Py_hash_t const lane = hash_of(values->items[i]);

		if (lane == HASH_ERR) {
			return HASH_ERR;
		}

		accumulated = rotate_left(accumulated + lane * XXH_PRIME_2) * XXH_PRIME_1;
	}

	Py_hash_t const hash = (Py_hash_t) (accumulated + (values->count ^ TUPLE_LENGTH_MASK));

	return hash == HASH_ERR ? HASH_IN_PLACE_OF_ERR : hash;
}

static inline Py_hash_t hash_of(PyObject * const value) {
	hashfunc const hash = Py_TYPE(value)->tp_hash;

	return hash != NULL ? hash(value) : PyObject_Hash(value);
}

static inline Py_uhash_t rotate_left(Py_uhash_t const bits) {
	return bits << XXH_ROTATION | bits >> (sizeof(bits) * CHAR_BIT - XXH_ROTATION);
}

#ifdef TESTING

#	include "testing.h"

static char const instances_source[] = {
#	embed "../tests/c/fixtures/hash/instances.py" suffix(, '\0')
};

static void * refuse_to_allocate(void * const context, size_t const size) {
	return NULL;
}

static void test_a_value_whose_type_has_no_hash_slot_yet_hashes_as_python_hashes_it(void) {
	static PyTypeObject never_readied = {
		PyVarObject_HEAD_INIT(NULL, 0)
		.tp_name = "salix.NeverReadied",
		.tp_basicsize = sizeof(PyObject),
		.tp_flags = Py_TPFLAGS_DEFAULT,
	};
	static struct {
		PyObject_HEAD
	} value = {PyObject_HEAD_INIT(&never_readied)};
	PyObject * const instance = testing_fixture(instances_source, "narrow");
	PyObject * * const slot = struct_slot(struct_type_of(instance), instance, 0);
	PyObject * const written = *slot;

	TEST_ASSERT_NULL(never_readied.tp_hash);

	*slot = (PyObject *) &value;

	Py_hash_t const hash = Struct_hash(instance);
	PyObject * const as_tuple = PyTuple_Pack(1, &value);

	*slot = written;

	TEST_ASSERT_EQUAL_INT64(PyObject_Hash(as_tuple), hash);

	Py_DECREF(as_tuple);
	Py_DECREF(instance);
}

static void test_a_wide_struct_without_memory_for_its_values_raises_memory_error(void) {
	PyObject * const instance = testing_fixture(instances_source, "wide");
	PyMemAllocatorEx working;

	PyMem_GetAllocator(PYMEM_DOMAIN_MEM, &working);

	PyMemAllocatorEx refusing = working;
	refusing.malloc = refuse_to_allocate;

	PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &refusing);

	Py_hash_t const hash = Struct_hash(instance);

	PyMem_SetAllocator(PYMEM_DOMAIN_MEM, &working);

	TEST_ASSERT_EQUAL_INT64(HASH_ERR, hash);
	TEST_ASSERT_TRUE(PyErr_ExceptionMatches(PyExc_MemoryError));

	PyErr_Clear();
	Py_DECREF(instance);
}

void hash_tests(void) {
	Unity.TestFile = __FILE__;

	RUN_TEST(test_a_value_whose_type_has_no_hash_slot_yet_hashes_as_python_hashes_it);
	RUN_TEST(test_a_wide_struct_without_memory_for_its_values_raises_memory_error);
}

#endif
