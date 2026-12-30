#!/usr/bin/env bash
set -euo pipefail
scratch=$1
size=$2
limit=$3
versions=$4
here=$(cd "$(dirname "$0")" && pwd)
for version in ${versions//,/ }; do
  for shape in random acyclic named-random; do
    "$here/run.sh" "$scratch" "$version" "$limit" hardware.py "$scratch/builds/$version" "$scratch/library.json" "$shape" "$size" ""
  done
done
