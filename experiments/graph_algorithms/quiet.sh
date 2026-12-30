#!/usr/bin/env bash
set -euo pipefail
scratch=$1
seconds=$2
threads=$3
largest=$4
for version in 3.14.10 3.14.10t; do
  "$(dirname "$0")/run.sh" "$scratch" "$version" 4G quiet.py "$scratch/builds/$version" "$scratch/library.json" "$seconds" "$threads" "$largest"
done
