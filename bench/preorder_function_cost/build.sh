#!/usr/bin/env bash
# build.sh <name> [version...]: builds $TREE twice, as $B/<name>-gcc (as in #436, with C asserts) and $B/<name>-zig (as the wheels are built)
set -euo pipefail
. "$(dirname "$0")/env.sh"
export ZIG_GLOBAL_CACHE_DIR=$B/zig-cache ZIG_LOCAL_CACHE_DIR=$B/zig-cache
name=$1; shift
cd $TREE
FLAGS=$($(base 3.14.10) build_config.py c-flags --strict --shipped) SOURCES=$($(base 3.14.10) build_config.py sources)
EXTRA=$($(base 3.14.10) -c 'import json;print(*json.load(open("nix/python-targets.json"))["platforms"]["manylinux-x86_64"]["extraFlags"])')
one() {
	local P=$(base $2) O=$B/$name-$1/$2
	mkdir -p $O/salix; cp salix/*.py* $O/salix/
	local INC=$($P -c 'import sysconfig;print(sysconfig.get_path("include"))') EXT=$($P -c 'import sysconfig;print(sysconfig.get_config_var("EXT_SUFFIX"))')
	case $1 in
		gcc) bash $CAP 2G $GCC $FLAGS -mtls-dialect=gnu -shared -fPIC -I$INC $SOURCES -o $O/salix/__init__$EXT ;;
		zig) bash $CAP 4G $ZIG cc -target $ZIG_TARGET $FLAGS $([[ $2 = *t ]] && echo -DPy_GIL_DISABLED=1) -fPIC -shared -I$INC $SOURCES $EXTRA -o $O/salix/__init__$EXT ;;
	esac
}
for v in ${@:-$FOUR}; do one gcc $v & one zig $v & done
wait
for v in ${@:-$FOUR}; do ls $B/$name-gcc/$v/salix/*.so $B/$name-zig/$v/salix/*.so >/dev/null; done
