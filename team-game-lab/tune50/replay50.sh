#!/usr/bin/env bash
# This offline entrypoint never starts a browser or enables an AutoPlay session.
set -eu
source "$(dirname "$0")/env50.sh"
test -f "$X/events.jsonl"
test -d "$X/frames"
test -f "$T/v6/model.json"
cd "$CODE50"
for task in learn50 hud50 train_gesture50 compare50 contextfit50 neighborfit50 heldout50 replay50 report50; do
    echo "$task"
    "$PY" "$task.py" >"$X/$task.log"
done
