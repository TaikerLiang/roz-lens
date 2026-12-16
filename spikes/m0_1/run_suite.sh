#!/usr/bin/env bash
# Runs the M0 + M0.1 suites with an interpreter that already has requirements.txt installed. Installs nothing.
# Usage: PYTHON=/path/to/venv/bin/python ./run_suite.sh [core|ui|isolation]
set -uo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-.venv/bin/python}; stage=${1:-core}; fail=0; skipped=0; log=$(mktemp); trap 'rm -f "$log"' EXIT
"$PY" -c 'import sys; assert sys.version_info >= (3, 12)' 2>/dev/null || { echo "PYTHON must point to Python 3.12+ with requirements.txt installed"; exit 2; }
t() { echo; echo "== $1"; shift; "$PY" -m pytest -q -rs -p no:cacheprovider "$@" | tee "$log"; [ "${PIPESTATUS[0]}" = 0 ] || fail=1; grep -q SKIPPED "$log" && skipped=1; }
case $stage in
  core)
    t "M0 git, storage, API" ../m0/test_git.py ../m0/test_store.py ../m0/test_api.py -k "not perf_large_repo"
    t "M0.1 anchors, GitLab probe, preflight, performance" test_diff.py test_gitlab_probe.py test_preflight.py test_perf.py -k "not page and not clicks and not padding and not refuses_wrong_map and not hygiene and not touches_monaco" ;;
  ui) t "Diff view in Chromium" test_diff.py ;;
  isolation) t "Ubuntu sandbox" test_sandbox_linux.py; t "Language servers in the sandbox" test_lsp_linux.py ;;
  *) echo "unknown stage: $stage"; exit 2 ;;
esac
echo
if [ $fail = 1 ]; then echo "stage '$stage': FAILED"; exit 1; fi
if [ $skipped = 1 ]; then echo "stage '$stage': NOT PROVEN - some tests were skipped"; exit 3; fi
echo "stage '$stage': PASSED"
