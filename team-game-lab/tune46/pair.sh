set -eu
export CANDIDATES=replay44-anchor-16,replay44-46-16,replay44-46-b8,replay44-46-b16
TEST_NAME=regular OFFSET=146110 "$PY" -Bu paired46.py >regular.log 2>&1
SHORT=1 TEST_NAME=short OFFSET=246251 "$PY" -Bu paired46.py >short.log 2>&1
