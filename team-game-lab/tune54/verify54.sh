#!/bin/sh
set -eu
bash tune53/verify53.sh
"${PY:-python3}" -m unittest test_strategy54
node test_navigation54.cjs
