#!/usr/bin/env bash
set -euo pipefail
scratch=$1
python=$2
script=$3
shift 3
here=$(cd "$(dirname "$0")" && pwd)
build=$scratch/builds/memcheck
(cd "$here/../.." && "$python" setup.py -q build_ext --build-lib "$build" --build-temp "$scratch/temp/memcheck")
(cd "$here" && "$python" setup.py -q build_ext --build-lib "$build" --build-temp "$scratch/temp/memcheck-experiment")
cd "$scratch/empty"
ulimit -s 8192
PYTHONMALLOC=malloc PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 PYTHONPATH="$build" exec "$CAP" 2G unshare -rn "$VALGRIND" --trace-children=yes --main-stacksize=8388608 --leak-check=full --show-leak-kinds=definite --errors-for-leak-kinds=definite --suppressions="$here/../../nix/memcheck.supp" --error-exitcode=9 "$python" "$here/$script" "$@"
