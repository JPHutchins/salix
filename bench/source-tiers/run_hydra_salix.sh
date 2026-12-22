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
CHECKOUT="$HERE/vendor/hydra-salix"
OMEGACONF="$HERE/vendor/omegaconf-salix"
for SUBMODULE in hydra-salix omegaconf-salix; do
    [[ -e "$HERE/vendor/$SUBMODULE/.git" ]] || { echo "submodule not initialized: $HERE/vendor/$SUBMODULE" >&2; exit 1; }
    PIN_SHA="$(git -C "$HERE" ls-tree HEAD "vendor/$SUBMODULE" | awk '{print $3}')"
    [[ "$(git -C "$HERE/vendor/$SUBMODULE" rev-parse HEAD)" == "$PIN_SHA" ]] || {
        echo "$SUBMODULE is not at the pinned commit: expected $PIN_SHA, at $(git -C "$HERE/vendor/$SUBMODULE" rev-parse HEAD)" >&2
        exit 1
    }
done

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
uv pip install --python "$VENV" --exclude-newer "$EXCLUDE_NEWER" -e "$CHECKOUT"
uv pip install --python "$VENV" --exclude-newer "$EXCLUDE_NEWER" -r "$CHECKOUT/requirements/dev.txt"
uv pip install --python "$VENV" --exclude-newer "$EXCLUDE_NEWER" -e "$OMEGACONF"
if [[ -d "$SALIX_WHEEL" ]]; then
    WHEEL_LINKS="$SALIX_WHEEL"
else
    WHEEL_LINKS="$(dirname "$SALIX_WHEEL")"
fi
uv pip install --python "$VENV" --no-index --find-links "$WHEEL_LINKS" --reinstall "salix==$SALIX_VERSION"

for TREE in "$OMEGACONF" "$CHECKOUT"; do
    if command -v java >/dev/null 2>&1; then
        ( cd "$TREE" && "$VENV/bin/python" setup.py antlr )
    else
        ( cd "$TREE" && nix shell nixpkgs#jdk17 --command "$VENV/bin/python" setup.py antlr )
    fi
done

(
    cd "$CHECKOUT"
    "$VENV/bin/python" -m pytest -p no:cacheprovider tests/ -q
)
