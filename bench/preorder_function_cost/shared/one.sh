#!/usr/bin/env bash
# one.sh <name>: like build.sh, with zig only
set -euo pipefail
. "$(dirname "$0")/../env.sh"
export ZIG_GLOBAL_CACHE_DIR=$B/zig-cache ZIG_LOCAL_CACHE_DIR=$B/zig-cache
cd $TREE
FLAGS=$($(base 3.14.10) build_config.py c-flags --strict --shipped) SOURCES=$($(base 3.14.10) build_config.py sources)
EXTRA=$($(base 3.14.10) -c 'import json;print(*json.load(open("nix/python-targets.json"))["platforms"]["manylinux-x86_64"]["extraFlags"])')
for v in $FOUR; do
	O=$B/$1-zig/$v P=$(base $v); mkdir -p $O/salix; cp salix/*.py* $O/salix/
	bash $CAP 4G $ZIG cc -target $ZIG_TARGET $FLAGS $([[ $v = *t ]] && echo -DPy_GIL_DISABLED=1) -fPIC -shared -I$($P -c 'import sysconfig;print(sysconfig.get_path("include"))') $SOURCES $EXTRA -o $O/salix/__init__$($P -c 'import sysconfig;print(sysconfig.get_config_var("EXT_SUFFIX"))') &
done
for job in $(jobs -p); do wait $job; done
