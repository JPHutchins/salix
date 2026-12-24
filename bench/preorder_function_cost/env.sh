: "${TREE:?the source tree to build}" "${B:?a scratch folder with an empty folder called empty}" "${CAP:?capped.sh <limit> <command>}" "${GCC:?}" "${ZIG:?}" "${VALGRIND:?}" "${VENVS:?the .venvs folder of a checkout, for the tests}"
base() { local v=${1%t}; [ "$v" = "$1" ] && echo ~/.local/share/uv/python/cpython-$v-linux-x86_64-gnu/bin/python${v%.*} || echo ~/.local/share/uv/python/cpython-$v+freethreaded-linux-x86_64-gnu/bin/python${v%.*}t; }
venv() { local v=${1%t}; [ "$v" = "$1" ] && echo $VENVS/${v%.*}/bin/python || echo $VENVS/${v%.*}t/bin/python; }
FOUR="3.10.22 3.14.10 3.14.10t 3.15.2"
ZIG_TARGET=x86_64-linux-gnu.2.17
