#!/bin/bash
set -eu
umask 077
: "${PY:?}" "${S:?}" "${PYTHONPATH:?}"
export PYTHONPATH="$PWD/frozen:$PYTHONPATH" PYTHONDONTWRITEBYTECODE=1
test -e approved.db
test -s frozen/team_mc.py
trap 'echo "$?" > exit59' EXIT
echo "$$" > runner.pid
start_test() {
 local name="$1" arm="$2" ref="$3"
 if [[ -s "runs/$name/done.json" ]]; then
   "$PY" -c 'from pathlib import Path;import json,sys;r=json.loads(Path(sys.argv[1]).read_text());assert r["goal"]==72000 and r["span"]>=72000' "runs/$name/done.json"
   return
 fi
 test ! -e "runs/$name"
 echo "$name" > current59
 export REFERENCE59="$ref"
 echo "start $name $(date)"
 if [[ "$arm" == "35" ]]; then
   "$PY" -u bench59.py 35 "$name" 72000
 else
   "$PY" -u flash59.py "$name"
 fi
 test -s "runs/$name/done.json"
 echo "end $name $(date)"
}
start_test a35 35 ''
start_test aflash flash a35
start_test bflash flash ''
start_test b35 35 bflash
start_test c35 35 ''
start_test cflash flash c35
echo done > current59
