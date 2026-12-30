set -eu
export TEST_SPACE="${TEST_SPACE:-AutoPlay-48}" FEEDBACK=1 CLARIFY=1 ALL_FEEDBACK=1
export OFFSET="${1:-481109}" TEST_NAME="${2:-live}" CANDIDATES="${3:-replay44-46-16,replay44-48-b64,replay44-48-p64}"
"$PY" -Bu "${CODE48:-.}/compare48.py"
