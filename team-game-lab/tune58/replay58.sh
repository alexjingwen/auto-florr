#!/bin/bash
# Run in a new private copy with a local MC server and the frozen model files.
set -eu
umask 077
: "${PY:?}" "${S:?}" "${PYTHONPATH:?}"
test -e seeds/identical/level.dat
test -e approved.db
test ! -e runs/m35 && test ! -e runs/mflash || exit 1
"$PY" -u bench58.py 35 m35 72000
"$PY" -u same_backend.py
"$PY" audit58.py
"$PY" verify58.py
