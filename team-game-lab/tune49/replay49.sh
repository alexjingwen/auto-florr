#!/bin/bash
# Non-interactive checks on already collected records. No browser or online client.
set -euo pipefail
source "$(dirname "$0")/env49.sh"
cd "$CODE49"
"$PY" -m unittest -q test49 runtime49_test
"$PY" outcomes49.py
"$PY" negatives49.py
"$PY" report49.py
