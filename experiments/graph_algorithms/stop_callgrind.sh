#!/usr/bin/env bash
set -euo pipefail
kill -TERM -- "-$(cat "$1/all_callgrind.pid")"
