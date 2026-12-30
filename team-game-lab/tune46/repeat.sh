set -eu
export CANDIDATES=replay44-46-t5
TEST_NAME=tap_regular OFFSET=146110 "$PY" -Bu paired46.py >tap_regular.log 2>&1
SHORT=1 TEST_NAME=tap_short OFFSET=246251 "$PY" -Bu paired46.py >tap_short.log 2>&1
