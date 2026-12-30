#include "algorithms.h"
#include "numbers.h"

struct tree {
	uint32_t count;
	uint32_t * node;
	uint32_t * index_plus_one;
	uint32_t * parent;
};

struct sources {
	uint32_t * starts;
	uint32_t * indexes;
};

struct forest {
	uint32_t * ancestor;
	uint32_t * highest;
	uint32_t * trail;
};

static bool tree_grow(struct tree * tree, struct compact_graph const * graph, uint32_t root);
static bool dominators_of_tree(
	struct dominators * dominators,
	struct tree const * tree,
	struct compact_graph const * graph
);
static void sources_fill(
	struct sources const * sources,
	struct tree const * tree,
	struct compact_graph const * graph
);
static uint32_t highest_source(struct forest const * forest, uint32_t source, uint32_t index);
static uint32_t common_dominator(uint32_t const * dominator, uint32_t index, uint32_t highest);

bool dominators_find(
	struct dominators * const dominators,
	struct compact_graph const * const graph,
	uint32_t const root
) {
	SCRATCH_OWNED(uint32_t, index_plus_one, graph->count);
	SCRATCH_OWNED(uint32_t, parent, graph->count);
	dominators->order = PyMem_RawMalloc(((size_t) graph->count + 1) * sizeof(uint32_t));
	struct tree tree = {
		.node = dominators->order,
		.index_plus_one = index_plus_one,
		.parent = parent,
	};

	return (
		dominators->order != NULL &&
		index_plus_one != NULL &&
		parent != NULL &&
		tree_grow(&tree, graph, root) &&
		dominators_of_tree(dominators, &tree, graph)
	);
}

static bool tree_grow(
	struct tree * const tree,
	struct compact_graph const * const graph,
	uint32_t const root
) {
	SCRATCH_OWNED(uint32_t, next_edge, graph->count);

	if (next_edge == NULL) {
		return false;
	}

	tree->node[0] = root;
	tree->index_plus_one[root] = 1;
	tree->count = 1;
	next_edge[0] = graph->starts[root];

	for (uint32_t index = 0;;) {
		if (next_edge[index] == graph->starts[tree->node[index] + 1]) {
			if (index == 0) {
				return true;
			}

			index = tree->parent[index];
			continue;
		}

		uint32_t const target = graph->targets[next_edge[index]];
		next_edge[index] += 1;

		if (tree->index_plus_one[target] == 0) {
			tree->parent[tree->count] = index;
			index = tree->count;
			tree->node[index] = target;
			tree->index_plus_one[target] = index + 1;
			next_edge[index] = graph->starts[target];
			tree->count += 1;
		}
	}
}

static bool dominators_of_tree(
	struct dominators * const dominators,
	struct tree const * const tree,
	struct compact_graph const * const graph
) {
	SCRATCH_OWNED(uint32_t, starts, (size_t) graph->count + 1);
	SCRATCH_OWNED(uint32_t, indexes, graph->starts[graph->count]);
	SCRATCH_OWNED(uint32_t, ancestor, graph->count);
	SCRATCH_OWNED(uint32_t, highest, graph->count);
	SCRATCH_OWNED(uint32_t, trail, graph->count);
	SCRATCH_OWNED(uint32_t, semidominator, graph->count);
	dominators->dominator = PyMem_RawCalloc((size_t) graph->count + 1, sizeof(uint32_t));

	if (
		starts == NULL ||
		indexes == NULL ||
		ancestor == NULL ||
		highest == NULL ||
		trail == NULL ||
		semidominator == NULL ||
		dominators->dominator == NULL
	) {
		return false;
	}

	struct forest const forest = {.ancestor = ancestor, .highest = highest, .trail = trail};
	sources_fill(&(struct sources){.starts = starts, .indexes = indexes}, tree, graph);
	dominators->count = tree->count;

	for (uint32_t index = 0; index < tree->count; index += 1) {
		ancestor[index] = tree->parent[index];
		semidominator[index] = tree->parent[index];
	}

	for (uint32_t index = tree->count - 1; index > 0; index -= 1) {
		for (uint32_t source = starts[index]; source < starts[index + 1]; source += 1) {
			semidominator[index] = Py_MIN(
				semidominator[index],
				highest_source(&forest, indexes[source], index)
			);
		}

		highest[index] = semidominator[index];
	}

	for (uint32_t index = 1; index < tree->count; index += 1) {
		dominators->dominator[index] = tree->parent[index];
		dominators->dominator[index] = common_dominator(
			dominators->dominator,
			index,
			semidominator[index]
		);
	}

	return true;
}

static void sources_fill(
	struct sources const * const sources,
	struct tree const * const tree,
	struct compact_graph const * const graph
) {
	for (uint32_t index = 0; index < tree->count; index += 1) {
		uint32_t const node = tree->node[index];

		for (uint32_t edge = graph->starts[node]; edge < graph->starts[node + 1]; edge += 1) {
			sources->starts[tree->index_plus_one[graph->targets[edge]] - 1] += 1;
		}
	}

	for (uint32_t index = 0; index < tree->count; index += 1) {
		sources->starts[index + 1] += sources->starts[index];
	}

	for (uint32_t index = tree->count; index > 0; index -= 1) {
		uint32_t const node = tree->node[index - 1];

		for (uint32_t edge = graph->starts[node]; edge < graph->starts[node + 1]; edge += 1) {
			uint32_t * const start = &sources->starts[
				tree->index_plus_one[graph->targets[edge]] -
				1
			];
			*start -= 1;
			sources->indexes[*start] = index - 1;
		}
	}
}

static uint32_t highest_source(
	struct forest const * const forest,
	uint32_t const source,
	uint32_t const index
) {
	if (source <= index) {
		return source;
	}

	uint32_t top = source;
	uint32_t depth = 0;

	for (; forest->ancestor[top] > index; depth += 1) {
		forest->trail[depth] = top;
		top = forest->ancestor[top];
	}

	for (; depth > 0; depth -= 1) {
		uint32_t const below = forest->trail[depth - 1];
		forest->highest[below] = Py_MIN(forest->highest[below], forest->highest[top]);
		forest->ancestor[below] = forest->ancestor[top];
		top = below;
	}

	return forest->highest[source];
}

static uint32_t common_dominator(
	uint32_t const * const dominator,
	uint32_t const index,
	uint32_t const highest
) {
	uint32_t common = dominator[index];

	while (common > highest) {
		common = dominator[common];
	}

	return common;
}
