#!/bin/sh
set -eu
bash tune52/verify52.sh
"${PY:-python3}" -m unittest test_strategy53
node test_capacity53.cjs
