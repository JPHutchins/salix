#!/usr/bin/env bash
set -euo pipefail
scratch=$1
cd "$(dirname "$0")"
[ "$(ps -o pgid= $$ | tr -d ' ')" = $$ ] || exec setsid --wait "$PWD/$(basename "$0")" "$@"
echo $$ > "$scratch/all_callgrind.pid"
both=3.14.10,3.14.10t
results=$scratch/results/callgrind
python3 callgrind.py "$scratch" "$results" $both random,acyclic,named-random,library,ontology 1000 L3,L2 ""
python3 callgrind.py "$scratch" "$results" $both random,acyclic,named-random 100000 L3,L2 ""
python3 callgrind.py "$scratch" "$results" $both near 100000 L2 "reachable;build"
python3 callgrind.py "$scratch" "$results" $both random,acyclic,named-random 1000000 L3 ""
rm "$scratch/all_callgrind.pid"
