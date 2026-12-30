#include "measured.h"

#include <stdint.h>

#include "arguments.h"
#include "owned.h"

enum callgrind_request : uint64_t {
	CALLGRIND_DUMP = 0x43540000,
	CALLGRIND_ZERO = 0x43540001,
	CALLGRIND_START = 0x43540004,
	CALLGRIND_STOP = 0x43540005,
};

static void request(enum callgrind_request request);

PyObject * measured(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	if (refused_argument_count("measured", 2, count)) {
		return NULL;
	}

	request(CALLGRIND_START);
	PY_OWNED(
		warmed,
		PyObject_IsTrue(arguments[1]) ? PyObject_CallNoArgs(arguments[0]) : Py_NewRef(Py_None)
	);

	if (warmed == NULL) {
		return NULL;
	}

	request(CALLGRIND_ZERO);
	PyObject * const result = PyObject_CallNoArgs(arguments[0]);
	request(CALLGRIND_DUMP);
	request(CALLGRIND_STOP);

	return result;
}

static void request(enum callgrind_request const request) {
	uint64_t const volatile arguments[6] = {request};
	uint64_t result = 0;

	__asm__ volatile (
		"rolq $3, %%rdi; rolq $13, %%rdi; rolq $61, %%rdi; rolq $51, %%rdi; xchgq %%rbx, %%rbx"
		: "=d"(result)
		: "a"(&arguments[0]), "0"(result)
		: "cc", "memory"
	);
}
