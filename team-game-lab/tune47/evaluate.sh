set -eu
export CANDIDATES=replay44-46-16,replay44-47-4,replay44-47-8,replay44-47-16,replay44-47-32,replay44-47-j8,replay44-47-j16,replay44-47-j32,replay44-47-j48,replay44-47-s8,replay44-47-s16,replay44-47-s32,replay44-47-s48,replay44-47-k8,replay44-47-k16,replay44-47-k32,replay44-47-k48
export SCALES=.81,1,1.23 TEST_SEED=146113
"$PY" "$PUB/tune46/mc46.py"
"$PY" "$PUB/tune46/probe46.py" >probe.log
"$PY" "$PUB/tune46/audit46.py" >directions.log
"$PY" "$PUB/tune46/florr46.py" >results/florr.jsonl
