# Run on a disposable snapshot after verify56 + verify_variants (D).
set -eu
export PY="${PY:-python3}" PUB="$PWD" AUTOPLAY_APP="$PWD" PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$PWD:$PWD/tune57/experiment" AUTOPLAY_QWEN_GRPO=0 AUTOPLAY_MC_DISCARD=1
git apply tune57/runtime.patch
cp -R tune57/runtime/. .
"$PY" -m unittest test_policy56 test_drop_routes57 test_net57 test_search57 test_reward57
for t in test_discard57 test_attack56 test_clear56 test_furnace56 test_output56; do node "$t.cjs";done
bash tune57/joy/materialize.sh
j=$PWD/tune57/joy
(cd "$j/core"; "$PY" -m unittest test_joy_pipeline)
(cd "$j/perf"; "$PY" -m unittest test_joy test_team_runtime)
(cd "$j/testmc"
 export PYTHONPATH="$j/testmc:$j/core:$j/perf:$PYTHONPATH"
 "$PY" -m unittest test_joy_mc
 node test_joy_bridge.cjs
 node test_hold.cjs
 cp "$PUB/test_discard57.cjs" .
 node test_discard57.cjs
)
(cd "$j/florr"
 "$PY" -m unittest test_ab test_field test_guest test_resume
 node --test test_field.mjs
)
cd tune57
(cd duel; "$PY" verify.py)
"$PY" check57.py
cd ..
git apply tune57/review/review.patch
"$PY" -m unittest discover -s tune57/review -p test_reassess57.py
(cd tune57/review; "$PY" -c 'import json,review_stats57;assert review_stats57.summary(json.load(open("review.json")))==json.load(open("metrics.json"))')
git apply tune57/review/history/window.patch
cp tune57/review/history/effects57.py .
"$PY" -m unittest discover -s tune57/review/history -p test_effects57.py
(cd tune57/review; "$PY" -c 'import json,review_stats57;assert review_stats57.summary(json.load(open("history/review.json")))==json.load(open("history/metrics.json"))')
"$PY" -m unittest test_policy56 test_drop_routes57 test_net57 test_search57 test_reward57
(cd tune57/joy; "$PY" -c 'import json,window57;assert window57.compare(json.load(open("window.json")))==json.load(open("day.json"))')
