#!/bin/sh
set -eu
bash tune54/verify54.sh
"${PY:-python3}" -m unittest test_prompt55
node test_nav55.cjs
if test -f tune55/results/summary.json;then
  "${PY:-python3}" tune55/score55.py | cmp - tune55/results/summary.json
  (cd tune55 && "${PY:-python3}" -m unittest test_reward55)
  work=$(mktemp -d)
  trap 'rm -f "$work"/steps.csv "$work"/boundaries.csv "$work"/events.csv "$work"/windows.csv "$work"/reward_audit.json && rmdir "$work"' EXIT
  cp tune55/results/steps.csv tune55/results/boundaries.csv tune55/results/events.csv "$work/"
  "${PY:-python3}" tune55/reward55.py "$work"
  cmp "$work/windows.csv" tune55/results/windows.csv
  cmp "$work/reward_audit.json" tune55/results/reward_audit.json
fi
