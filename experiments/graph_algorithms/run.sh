#!/usr/bin/env bash
set -euo pipefail
scratch=$1
version=$2
limit=$3
script=$4
shift 4
here=$(cd "$(dirname "$0")" && pwd)
cd "$scratch/empty"
PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 PYTHONPATH="$scratch/builds/$version" exec "$CAP" "$limit" unshare -rn "$scratch/rustworkx/$version/bin/python" "$here/$script" "$@"
