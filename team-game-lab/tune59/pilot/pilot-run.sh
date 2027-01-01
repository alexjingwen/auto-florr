#!/bin/bash
set -eu
umask 077
: "${PY:?}" "${S:?}" "${PYTHONPATH:?}"
export PYTHONPATH="$PWD/frozen:$PYTHONPATH" PYTHONDONTWRITEBYTECODE=1
test -s frozen/team_mc.py
test -s approved.db
test ! -e runs/c35
test ! -e runs/cflash
trap 'echo "$?" > exit59' EXIT
"$PY" -u short59.py 35
"$PY" -u short59.py flash
