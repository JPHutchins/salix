#include "algorithms.h"
#include "numbers.h"

enum : uint32_t { UNVISITED = 0, FINISHED = UINT32_MAX };

struct frame {
	uint32_t node;
	uint32_t next_edge;
	uint32_t index;
};

struct search {
	struct compact_graph const * graph;
	struct components * components;
	uint32_t * low;
	uint32_t * path;
	struct frame * frames;
	uint32_t visited;
	uint32_t path_size;
	uint32_t depth;
};

static void search_from(struct search * search, uint32_t root);
static void open_frame(struct search * search, uint32_t node);
static void close_frame(struct search * search);
static void finish_component(struct search * search, uint32_t node);
static void lower(uint32_t * low, uint32_t candidate);

bool components_find(
	struct components * const components,
	struct compact_graph const * const graph
) {
	SCRATCH_OWNED(uint32_t, low, graph->count);
	SCRATCH_OWNED(uint32_t, path, graph->count);
	SCRATCH_OWNED(struct frame, frames, graph->count);
	components->members = PyMem_RawMalloc(((size_t) graph->count + 1) * sizeof(uint32_t));
	components->ends = PyMem_RawMalloc(((size_t) graph->count + 1) * sizeof(uint32_t));

	if (
		low == NULL ||
		path == NULL ||
		frames == NULL ||
		components->members == NULL ||
		components->ends == NULL
	) {
		return false;
	}

	struct search search = {
		.graph = graph,
		.components = components,
		.low = low,
		.path = path,
		.frames = frames,
	};

	for (uint32_t node = 0; node < graph->count; node += 1) {
		if (low[node] == UNVISITED) {
			search_from(&search, node);
		}
	}

	return true;
}

static void search_from(struct search * const search, uint32_t const root) {
	open_frame(search, root);

	while (search->depth > 0) {
		struct frame * const frame = &search->frames[search->depth - 1];

		if (frame->next_edge == search->graph->starts[frame->node + 1]) {
			close_frame(search);
			continue;
		}

		uint32_t const target = search->graph->targets[frame->next_edge];
		frame->next_edge += 1;

		if (search->low[target] == UNVISITED) {
			open_frame(search, target);
		} else {
			lower(&search->low[frame->node], search->low[target]);
		}
	}
}

static void open_frame(struct search * const search, uint32_t const node) {
	search->visited += 1;
	search->low[node] = search->visited;
	search->path[search->path_size] = node;
	search->path_size += 1;
	search->frames[search->depth] = (struct frame){
		.node = node,
		.next_edge = search->graph->starts[node],
		.index = search->visited,
	};
	search->depth += 1;
}

static void close_frame(struct search * const search) {
	search->depth -= 1;
	struct frame const closed = search->frames[search->depth];

	if (search->low[closed.node] == closed.index) {
		finish_component(search, closed.node);
	} else {
		lower(&search->low[search->frames[search->depth - 1].node], search->low[closed.node]);
	}
}

static void finish_component(struct search * const search, uint32_t const node) {
	struct components * const components = search->components;
	uint32_t end = components->count == 0 ? 0 : components->ends[components->count - 1];

	do {
		search->path_size -= 1;
		components->members[end] = search->path[search->path_size];
		search->low[components->members[end]] = FINISHED;
		end += 1;
	} while (components->members[end - 1] != node);

	components->ends[components->count] = end;
	components->count += 1;
}

static void lower(uint32_t * const low, uint32_t const candidate) {
	*low = Py_MIN(*low, candidate);
}
