#!/usr/bin/env bash
set -euo pipefail
scratch=$1
cd "$(dirname "$0")/../.."
locked() { PYTHONPATH= uv run --isolated --frozen --managed-python --python 3.14.10 --only-group "$@"; }
jphfmt --check experiments/graph_algorithms/src/*.[ch]
locked lint ruff format --line-length 100 --check experiments/graph_algorithms
locked lint ruff check experiments/graph_algorithms
cd experiments/graph_algorithms
strict="mypy --strict --warn-unused-ignores"
MYPYPATH=../.. locked tooling $strict setup.py
MYPYPATH=../.. locked tooling $strict --python-executable "$scratch/rustworkx/3.14.10/bin/python" $(ls ./*.py | grep -v setup.py)
