# Source from Bash in a new shell. Store all private runs outside the repository.
export CODE49="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export T="${T:-${LUMINE_RUNS:?Use the absolute local run root}/tune49}"
source "$CODE49/../tune48/env48.sh"
export PRIOR="$LUMINE_RUNS/tune48"
export PYTHONPATH="$CODE49:$PYTHONPATH"
umask 077
mkdir -p "$T/results"
