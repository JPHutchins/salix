#!/usr/bin/env bash
# ndebug.sh: gcc builds of $TREE for 3.10.22 and 3.14.10 that differ in one thing: NDEBUG, the hardening of the nix gcc wrapper, setup.py
set -euo pipefail
. "$(dirname "$0")/env.sh"
cd $TREE
FLAGS=$($(base 3.14.10) build_config.py c-flags --strict --shipped) SOURCES=$($(base 3.14.10) build_config.py sources)
for v in 3.10.22 3.14.10 3.14.10t; do
	P=$(base $v); INC=$($P -c 'import sysconfig;print(sysconfig.get_path("include"))') EXT=$($P -c 'import sysconfig;print(sysconfig.get_config_var("EXT_SUFFIX"))')
	for n in plain ndebug unhardened both; do
		O=$B/gcc-$n/$v; mkdir -p $O/salix; cp salix/*.py* $O/salix/
		(
			case $n in unhardened | both) export NIX_HARDENING_ENABLE= ;; esac
			case $n in ndebug | both) FLAGS="$FLAGS -DNDEBUG" ;; esac
			bash $CAP 2G $GCC $FLAGS -mtls-dialect=gnu -shared -fPIC -I$INC $SOURCES -o $O/salix/__init__$EXT
		) &
	done
	wait
done
