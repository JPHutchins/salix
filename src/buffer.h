#pragma once

#include <Python.h>
#include <stdbool.h>

#include "owned.h"
#include "result.h"

enum { BUFFER_INLINE_CAPACITY = 16 };

struct reference {
	PyObject * object;
};

struct buffer {
	struct reference * heap;
	Py_ssize_t size;
	Py_ssize_t capacity;
	struct reference inlined[BUFFER_INLINE_CAPACITY];
};

#define BUFFER_OWNED(name) \
	__attribute__((cleanup(buffer_release))) struct buffer name = { \
		.capacity = BUFFER_INLINE_CAPACITY, \
	}

static inline PyObject * buffer_take_last(struct buffer * buffer);
static inline enum result buffer_append_tuple(struct buffer * buffer, PyObject * tuple);
static inline bool buffer_append_next(struct buffer * buffer, PyObject * iterator);
static inline enum result buffer_append(struct buffer * buffer, PyObject * object);
static inline enum result buffer_reserve(struct buffer * buffer, Py_ssize_t extra);
static inline struct reference * buffer_references(struct buffer * buffer);

static inline enum result buffer_extend(struct buffer * const buffer, PyObject * const iterable) {
	if (PyTuple_CheckExact(iterable)) {
		return buffer_append_tuple(buffer, iterable);
	}

	PY_OWNED(iterator, PyObject_GetIter(iterable));

	if (iterator == NULL) {
		return RESULT_ERROR;
	}

	while (buffer_append_next(buffer, iterator)) {
	}

	return PyErr_Occurred() == NULL ? RESULT_OK : RESULT_ERROR;
}

static inline PyObject * buffer_into_tuple(struct buffer * const buffer) {
	PyObject * const tuple = PyTuple_New(buffer->size);

	for (Py_ssize_t index = 0; tuple != NULL && index < buffer->size; index += 1) {
		PyTuple_SET_ITEM(tuple, index, buffer_references(buffer)[index].object);
	}

	buffer->size = tuple != NULL ? 0 : buffer->size;

	return tuple;
}

static inline void buffer_release(struct buffer * const buffer) {
	while (buffer->size > 0) {
		Py_DECREF(buffer_take_last(buffer));
	}

	PyMem_Free(buffer->heap);
}

static inline PyObject * buffer_take_last(struct buffer * const buffer) {
	buffer->size -= 1;

	return buffer_references(buffer)[buffer->size].object;
}

static inline enum result buffer_append_tuple(
	struct buffer * const buffer,
	PyObject * const tuple
) {
	if (buffer_reserve(buffer, PyTuple_GET_SIZE(tuple)) != RESULT_OK) {
		return RESULT_ERROR;
	}

	for (Py_ssize_t index = 0; index < PyTuple_GET_SIZE(tuple); index += 1) {
		buffer_references(buffer)[buffer->size + index].object = Py_NewRef(
			PyTuple_GET_ITEM(tuple, index)
		);
	}

	buffer->size += PyTuple_GET_SIZE(tuple);

	return RESULT_OK;
}

static inline bool buffer_append_next(struct buffer * const buffer, PyObject * const iterator) {
	PY_OWNED(object, PyIter_Next(iterator));

	return object != NULL && buffer_append(buffer, object) == RESULT_OK;
}

static inline enum result buffer_append(struct buffer * const buffer, PyObject * const object) {
	if (buffer_reserve(buffer, 1) != RESULT_OK) {
		return RESULT_ERROR;
	}

	buffer_references(buffer)[buffer->size].object = Py_NewRef(object);
	buffer->size += 1;

	return RESULT_OK;
}

static inline enum result buffer_reserve(struct buffer * const buffer, Py_ssize_t const extra) {
	if (extra <= buffer->capacity - buffer->size) {
		return RESULT_OK;
	}

	if (extra > PY_SSIZE_T_MAX / (Py_ssize_t) sizeof(struct reference) - buffer->size) {
		PyErr_NoMemory();

		return RESULT_ERROR;
	}

	Py_ssize_t const capacity = Py_MAX(2 * buffer->capacity, buffer->size + extra);
	struct reference * const heap = PyMem_Realloc(
		buffer->heap,
		(size_t) capacity * sizeof(struct reference)
	);

	if (heap == NULL) {
		PyErr_NoMemory();

		return RESULT_ERROR;
	}

	for (Py_ssize_t index = 0; buffer->heap == NULL && index < buffer->size; index += 1) {
		heap[index] = buffer->inlined[index];
	}

	buffer->heap = heap;
	buffer->capacity = capacity;

	return RESULT_OK;
}

static inline struct reference * buffer_references(struct buffer * const buffer) {
	return buffer->heap != NULL ? buffer->heap : buffer->inlined;
}
