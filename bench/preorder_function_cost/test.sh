#!/usr/bin/env bash
# test.sh <build> <version> <pytest args...>: the tests of cdd6660 against a build
. "$(dirname "$0")/env.sh"
b=$B/$1/$2 v=$2; shift 2
cd $B/trees/base/tests
export PYTHONPATH=$b PYTHONDONTWRITEBYTECODE=1
bash $CAP 2G timeout 400 $(venv $v) -c "
import ctypes, sys
ctypes.CDLL(None).prctl(4, 0)
import salix; assert salix.__file__.startswith('$b'), salix.__file__
assert sys.version.split()[0] == '${v%t}', sys.version
import pytest; sys.exit(pytest.main(sys.argv[1:]))" -p no:cacheprovider -q "$@"
