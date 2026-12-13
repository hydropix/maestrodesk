#!/usr/bin/env bash
# Runs one command under the same isolation as tests/run.sh (tests/isolation.sh): for test modules launched
# outside run.sh, e.g. the tests of a private module of an instance:
#   MAESTRO_ENGINE=~/src/maestrodesk bash ~/src/maestrodesk/tests/isolated.sh \
#     ~/dispatch/.venv/bin/python -m unittest test_openproject test_ticket_nouveau
# The command runs in the current folder; leftover test processes are stopped at the end; its exit code is kept.
set -u
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
(($#)) || { sed -n '2,6p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2; exit 2; }
. "$ROOT/tests/isolation.sh"
SCRATCH=$(mktemp -d "${TMPDIR:-/tmp}/maestro-tests-XXXXXX")
mkdir "$SCRATCH/tmp"
isolate_tests "$ROOT" "$SCRATCH"
export TMPDIR=$SCRATCH/tmp PYTHONDONTWRITEBYTECODE=1 MAESTRO_I18N_STRICT=1
"$@"
rc=$?
end_tests
rm -rf "$SCRATCH"
exit $rc
