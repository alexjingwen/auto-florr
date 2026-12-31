#!/bin/sh
# Use a throwaway copy of team-game-lab after verifying the initial tune56 build.
set -eu
export AUTOPLAY_QWEN_GRPO=0
"${PY:-python3}" tune56/score56.py tune56/effects | cmp - tune56/effects/summary.json
git apply --check tune56/effects/change.patch
git apply tune56/effects/change.patch
"${PY:-python3}" -m unittest test_policy56
git apply --check tune56/recovery/change.patch
git apply tune56/recovery/change.patch
cp tune56/recovery/test_clear56.cjs .
"${PY:-python3}" -m unittest test_policy56
node test_clear56.cjs
bash tune56/verify56.sh
"${PY:-python3}" tune56/score56.py tune56/recovery | cmp - tune56/recovery/summary.json
git apply --check tune56/context/change.patch
git apply tune56/context/change.patch
"${PY:-python3}" -m unittest test_policy56
node test_clear56.cjs
if test -s tune56/context/summary.json;then
  "${PY:-python3}" tune56/score56.py tune56/context | cmp - tune56/context/summary.json
fi
if test -s tune56/context/forks.json;then
  "${PY:-python3}" tune56/experiment/audit56.py tune56/context
  "${PY:-python3}" tune56/experiment/contrast56.py tune56/context | cmp - tune56/context/contrast.json
fi
"${PY:-python3}" tune56/experiment/compare_all56.py | cmp - tune56/results/stages.json
"${PY:-python3}" tune56/experiment/check_release56.py
"${PY:-python3}" tune56/experiment/diagnose56.py | cmp - tune56/results/diagnostics.json
"${PY:-python3}" tune56/experiment/kb_counts56.py | cmp - tune56/results/card_counts.json
"${PY:-python3}" tune56/experiment/inventory_rank56.py | cmp - tune56/results/inventory_rank.json
