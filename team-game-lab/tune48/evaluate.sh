set -eu
export CANDIDATES=replay44-46-16,replay44-47-j48,replay44-47-k48,replay44-47-s48,replay44-48-b8,replay44-48-b24,replay44-48-b48,replay44-48-b64,replay44-48-h8,replay44-48-h24,replay44-48-h48,replay44-48-h64,replay44-48-l8,replay44-48-l24,replay44-48-l48,replay44-48-l64,replay44-48-p8,replay44-48-p24,replay44-48-p48,replay44-48-p64,replay44-48-m20,replay44-48-m40,replay44-48-m60,replay44-48-m80
export SCALES=.81,1,1.23 TEST_SEED=146113
"$PY" "$PUB/tune46/mc46.py"
"$PY" "${CODE48:-.}/audit48.py"
"$PY" "$PUB/tune46/probe46.py" >probe.log
"$PY" "$PUB/tune47/checks47.py"
"$PY" "$PUB/tune46/audit46.py" >directions.log
"$PY" "$PUB/tune46/florr46.py" >results/florr.jsonl
