#!/usr/bin/env bash
set -euo pipefail

PYTHON_VERSION=3.13
EXCLUDE_NEWER=2026-10-15T00:00:00Z

usage() {
    echo "usage: $0 --salix-wheel <wheel-or-dir> [--workdir <dir>] [--keep-venv]" >&2
    exit 2
}

SALIX_WHEEL=""
WORKDIR=""
KEEP_VENV=0
OWNED_WORKDIR=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --salix-wheel) [[ $# -ge 2 && $2 != -* ]] || usage; SALIX_WHEEL="$2"; shift 2 ;;
        --workdir) [[ $# -ge 2 && $2 != -* ]] || usage; WORKDIR="$(realpath "$2")"; shift 2 ;;
        --keep-venv) KEEP_VENV=1; shift ;;
        *) usage ;;
    esac
done
[[ -n "$SALIX_WHEEL" ]] || usage
[[ -e "$SALIX_WHEEL" ]] || { echo "salix wheel not found: $SALIX_WHEEL" >&2; exit 1; }

HERE="$(cd "$(dirname "$0")" && pwd)"
SALIX_VERSION="$(uv version --short --frozen --directory "$HERE/../..")"
CHECKOUT="$HERE/vendor/transformers-salix"
[[ -e "$CHECKOUT/.git" ]] || { echo "submodule not initialized: $CHECKOUT" >&2; exit 1; }

PIN_SHA="$(git -C "$HERE" ls-tree HEAD vendor/transformers-salix | awk '{print $3}')"
[[ "$(git -C "$CHECKOUT" rev-parse HEAD)" == "$PIN_SHA" ]] || {
    echo "checkout is not at the pinned commit: expected $PIN_SHA, at $(git -C "$CHECKOUT" rev-parse HEAD)" >&2
    exit 1
}

if [[ -z "$WORKDIR" ]]; then
    WORKDIR="$(mktemp -d)"
    OWNED_WORKDIR=1
fi
VENV="$WORKDIR/venv"

cleanup() {
    status=$?

    if [[ "$KEEP_VENV" -eq 0 ]]; then
        rm -rf "$VENV"

        if [[ "$OWNED_WORKDIR" -eq 1 ]]; then
            rm -rf "$WORKDIR"
        fi
    elif [[ "$KEEP_VENV" -eq 1 ]]; then
        echo "venv kept: $VENV"
    fi

    exit "$status"
}
trap cleanup EXIT

if [[ ! -d "$VENV" ]]; then
    uv venv --python "$PYTHON_VERSION" "$VENV"
fi
uv pip install --python "$VENV" --index https://download.pytorch.org/whl/cpu --no-deps torch==2.14.1 torchvision==0.29.1
uv pip install --python "$VENV" --exclude-newer "$EXCLUDE_NEWER" -e "$CHECKOUT[torch,testing]" torchvision==0.29.1
if [[ -d "$SALIX_WHEEL" ]]; then
    WHEEL_LINKS="$SALIX_WHEEL"
else
    WHEEL_LINKS="$(dirname "$SALIX_WHEEL")"
fi
uv pip install --python "$VENV" --no-index --find-links "$WHEEL_LINKS" --reinstall "salix==$SALIX_VERSION"

(
    cd "$CHECKOUT"
    "$VENV/bin/python" -m pytest -p no:cacheprovider -q \
        tests/utils tests/trainer/test_training_args.py tests/generation/test_configuration_utils.py
)
