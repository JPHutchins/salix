#!/usr/bin/env bash
set -euo pipefail
repository=$(cd "$(dirname "$0")/../.." && pwd)
scratch=$1
versions=$2
cd "$repository"
for version in ${versions//,/ }; do
  python="uv run --isolated --frozen --managed-python --python $version --only-group build python"
  mkdir -p "$scratch/builds/$version"
  [ -d "$scratch/builds/$version/salix" ] || SALIX_STRICT=1 $python setup.py -q build_ext --build-lib "$scratch/builds/$version" --build-temp "$scratch/temp/$version"
  (cd experiments/graph_algorithms && $python setup.py -q build_ext --build-lib "$scratch/builds/$version" --build-temp "$scratch/temp/$version-experiment")
done
