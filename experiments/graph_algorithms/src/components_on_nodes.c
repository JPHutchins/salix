#include "components_on_nodes.h"

#include <stdbool.h>

#include "arguments.h"
#include "numbering.h"
#include "numbers.h"
#include "owned.h"
#include "successors.h"
#include "visit.h"

enum : uint32_t { FINISHED = UINT32_MAX };
enum { FRAMES_FIRST_CAPACITY = 16 };

struct frame {
	PyObject * edges;
	Py_ssize_t next_edge;
	uint32_t node;
};

struct frames {
	struct frame * items;
	size_t size;
	size_t capacity;
};

#define FRAMES_OWNED(name) \
	__attribute__((cleanup(frames_release))) struct frames name = {}

struct search {
	struct successors successors;
	struct numbering * numbering;
	struct numbers * low;
	struct numbers * path;
	struct frames * frames;
	struct buffer * components;
};

static PyObject * components(PyObject * successors, PyObject * roots);
static enum result search_from(void * search, PyObject * root);
static enum result follow_next_edge(struct search * search);
static enum result open_frame(struct search * search, struct numbered node);
static enum result close_frame(struct search * search);
static enum result finish_component(struct search * search, uint32_t node);
static void lower(uint32_t * low, uint32_t candidate);
static enum result frames_reserve_one(struct frames * frames);
static void frames_release(struct frames * frames);

PyObject * components_on_nodes(
	PyObject * const module,
	PyObject * const * const arguments,
	Py_ssize_t const count
) {
	return (
		refused_argument_count("components_on_nodes", 2, count) ? NULL :
		components(arguments[0], arguments[1])
	);
}

static PyObject * components(PyObject * const successors, PyObject * const roots) {
	PY_OWNED(held_successors, Py_NewRef(successors));
	PY_OWNED(held_roots, Py_NewRef(roots));
	NUMBERING_OWNED(numbering);
	NUMBERS_OWNED(low);
	NUMBERS_OWNED(path);
	FRAMES_OWNED(frames);
	BUFFER_OWNED(components);
	struct search search = {
		.successors = successors_from(held_successors),
		.numbering = &numbering,
		.low = &low,
		.path = &path,
		.frames = &frames,
		.components = &components,
	};

	return (
		visit_all(held_roots, search_from, &search) != RESULT_OK ? NULL :
		buffer_into_tuple(&components)
	);
}

static enum result search_from(void * const context, PyObject * const root) {
	struct search * const search = context;
	struct numbered const node = numbering_add(search->numbering, root);
	enum result result = (
		node.tag == NUMBERED_NEW ? open_frame(search, node) :
		node.tag == NUMBERED_KNOWN ? RESULT_OK :
		RESULT_ERROR
	);

	while (result == RESULT_OK && search->frames->size > 0) {
		result = follow_next_edge(search);
	}

	return result;
}

static enum result follow_next_edge(struct search * const search) {
	struct frame * const frame = &search->frames->items[search->frames->size - 1];

	if (frame->next_edge == PyTuple_GET_SIZE(frame->edges)) {
		return close_frame(search);
	}

	struct numbered const target = numbering_add(
		search->numbering,
		PyTuple_GET_ITEM(frame->edges, frame->next_edge)
	);
	frame->next_edge += 1;

	switch (target.tag) {
		case NUMBERED_NEW:
			return open_frame(search, target);
		case NUMBERED_KNOWN:
			lower(&search->low->items[frame->node], search->low->items[target.number]);

			return RESULT_OK;
		case NUMBERED_ERROR:
			return RESULT_ERROR;
	}

	Py_UNREACHABLE();
}

static enum result open_frame(struct search * const search, struct numbered const node) {
	if (
		frames_reserve_one(search->frames) != RESULT_OK ||
		numbers_append(search->low, node.number) != RESULT_OK ||
		numbers_append(search->path, node.number) != RESULT_OK
	) {
		return RESULT_ERROR;
	}

	PyObject * const edges = successors_tuple(
		&search->successors,
		numbering_node(search->numbering, node.number)
	);

	if (edges == NULL) {
		return RESULT_ERROR;
	}

	search->frames->items[search->frames->size] = (struct frame){
		.edges = edges,
		.node = node.number,
	};
	search->frames->size += 1;

	return RESULT_OK;
}

static enum result close_frame(struct search * const search) {
	search->frames->size -= 1;
	struct frame const closed = search->frames->items[search->frames->size];
	PY_OWNED(edges, closed.edges);

	if (search->low->items[closed.node] == closed.node) {
		return finish_component(search, closed.node);
	}

	lower(
		&search->low->items[search->frames->items[search->frames->size - 1].node],
		search->low->items[closed.node]
	);

	return RESULT_OK;
}

static enum result finish_component(struct search * const search, uint32_t const node) {
	struct numbers * const path = search->path;
	size_t start = path->size - 1;

	while (path->items[start] != node) {
		start -= 1;
	}

	PY_OWNED(members, PyTuple_New((Py_ssize_t) (path->size - start)));

	if (members == NULL) {
		return RESULT_ERROR;
	}

	for (size_t position = start; position < path->size; position += 1) {
		search->low->items[path->items[position]] = FINISHED;
		PyTuple_SET_ITEM(
			members,
			(Py_ssize_t) (position - start),
			Py_NewRef(numbering_node(search->numbering, path->items[position]))
		);
	}

	path->size = start;

	return buffer_append(search->components, members);
}

static void lower(uint32_t * const low, uint32_t const candidate) {
	*low = Py_MIN(*low, candidate);
}

static enum result frames_reserve_one(struct frames * const frames) {
	if (frames->size < frames->capacity) {
		return RESULT_OK;
	}

	size_t const capacity = Py_MAX(FRAMES_FIRST_CAPACITY, 2 * frames->capacity);
	struct frame * const items = PyMem_RawRealloc(frames->items, capacity * sizeof(struct frame));

	if (items == NULL) {
		PyErr_NoMemory();

		return RESULT_ERROR;
	}

	frames->items = items;
	frames->capacity = capacity;

	return RESULT_OK;
}

static void frames_release(struct frames * const frames) {
	while (frames->size > 0) {
		frames->size -= 1;
		Py_DECREF(frames->items[frames->size].edges);
	}

	PyMem_RawFree(frames->items);
}
