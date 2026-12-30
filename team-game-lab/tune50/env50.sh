# Source from Bash after setting LUMINE_RUNS, PY, ROOT and APP.
: "${LUMINE_RUNS:?absolute root of local runs required}"
export CODE50="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export T="${T:-$LUMINE_RUNS/tune49}"
source "$CODE50/../tune49/env49.sh"
export X="${X:-$LUMINE_RUNS/tune50}"
export PYTHONPATH="$CODE50/runtime:$CODE50:$PYTHONPATH"
export OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 OMP_NUM_THREADS=1
umask 077
