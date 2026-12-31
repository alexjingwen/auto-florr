#!/bin/sh
set -eu
bash tune55/verify55.sh
"${PY:-python3}" -m unittest test_policy56
node test_furnace56.cjs
node test_attack56.cjs
node test_output56.cjs
export PYTHONPATH="$PWD:$PWD/tune56/experiment:${PYTHONPATH:-}"
"${PY:-python3}" -m unittest test_grpo56
"${PY:-python3}" tune56/experiment/audit56.py tune56/results
"${PY:-python3}" tune56/experiment/contrast56.py tune56/results | cmp - tune56/results/contrast.json
if test -f tune56/results/summary.json;then
  "${PY:-python3}" tune56/experiment/compare56.py tune55/results tune56/results | cmp - tune56/results/compare.json
  "${PY:-python3}" tune56/score56.py | cmp - tune56/results/summary.json
fi
