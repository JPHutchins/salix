#!/usr/bin/env bash
set -euo pipefail
scratch=$1
repository=$(cd "$(dirname "$0")/../.." && pwd)
planted() {
  local folder=$scratch/faults/$1 file=$2 from=$3 to=$4
  mkdir -p "$folder/builds/3.14.10" "$folder/empty"
  ln -sfn "$scratch/rustworkx" "$folder/rustworkx"
  cp -r "$repository/." "$folder/source" 2>/dev/null || true
  python3 - "$folder/source/experiments/graph_algorithms/src/$file" "$from" "$to" <<'P'
import sys
from pathlib import Path
path = Path(sys.argv[1])
text = path.read_text()
assert text.count(sys.argv[2]) == 1, (sys.argv[2], text.count(sys.argv[2]))
path.write_text(text.replace(sys.argv[2], sys.argv[3]))
P
  cp -r "$scratch/builds/3.14.10/salix" "$folder/builds/3.14.10/"
  (cd "$folder/source/experiments/graph_algorithms" && rm -rf build && uv run --isolated --frozen --managed-python --python 3.14.10 --only-group build python setup.py -q build_ext --build-lib "$folder/builds/3.14.10" --build-temp "$folder/temp" 2> "$folder/build.log")
  printf '%s: ' "$1"
  if "$folder/source/experiments/graph_algorithms/run.sh" "$folder" 3.14.10 2G correctness.py "$folder/builds/3.14.10" 300 2 > "$folder/log" 2>&1; then echo "NOT NOTICED"; else grep -E '^ +(File|same|assert|topo|refuse)' "$folder/log" | grep -v 'line .* in main' | tail -2 | tr -s ' ' | tr '\n' ' ' || printf 'crashed'; echo; fi
  rm -rf "$folder/source" "$folder/temp"
}
planted low-not-lowered components.c "*low = Py_MIN(*low, candidate);" "(void) candidate;"
planted finished-forgotten components.c "search->low[components->members[end]] = FINISHED;" ""
planted low-not-lowered-on-nodes components_on_nodes.c "*low = Py_MIN(*low, candidate);" "(void) candidate;"
planted finished-forgotten-on-nodes components_on_nodes.c "search->low->items[path->items[position]] = FINISHED;" ""
planted parent-as-dominator dominators.c "while (common > highest) {" "while (common > highest && common > UINT32_MAX - 1) {"
planted paths-not-compared dominators.c "Py_MIN(forest->highest[below], forest->highest[top])" "forest->highest[below]"
planted seen-ignored reach.c "waiting_for[graph->targets[edge]] == 0" "waiting_for[graph->targets[edge]] <= 1"
planted cycle-accepted results.c "order.count < graph->count" "order.count > graph->count"
planted equal-nodes-apart numbering.c "if (equal != 0) {" "if (equal < 0) {"
planted last-edge-lost reach.c "reached_add(reached, graph->targets[edge]);" "reached_add(reached, graph->targets[edge == graph->starts[node + 1] - 1 ? graph->starts[node] : edge]);"
