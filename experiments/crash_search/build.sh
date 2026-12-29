#!/usr/bin/env bash
set -euo pipefail

commit=$1
version=$2
builds=$3

repository=$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)
destination=$builds/${commit:0:12}/$version
python=$(uv python find --managed-python --no-project "$version")
source_tree=$(mktemp -d)
trap 'rm -r "$source_tree"' EXIT

git -C "$repository" archive "$commit" | tar -x -C "$source_tree"
mkdir -p "$destination/salix"
cd "$source_tree"
mapfile -t flags < <(python3 build_config.py c-flags --strict)
mapfile -t sources < <(python3 build_config.py sources)
zig cc -target x86_64-linux-gnu.2.17 -mcpu=x86_64 "${flags[@]}" -g \
    $([[ $version == *t ]] && echo -DPy_GIL_DISABLED=1) \
    -fPIC -shared \
    -I"$("$python" -c 'import sysconfig; print(sysconfig.get_path("include"))')" \
    "${sources[@]}" \
    -o "$destination/salix/__init__$("$python" -c 'import sysconfig; print(sysconfig.get_config_var("EXT_SUFFIX"))')"
echo "$destination"
