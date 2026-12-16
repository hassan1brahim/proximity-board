#!/bin/bash
# Every 15 min: retry only the company boards that failed their last check,
# so a dead board is confirmed (and notified) within ~15 min, not 2 hours.
set -uo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
PY="${JOBBOARD_PYTHON:-/opt/homebrew/bin/python3}"
[ -x "$PY" ] || PY=/usr/bin/python3
cd "$REPO" || exit 1
echo "$(date '+%Y-%m-%d %H:%M:%S') $("$PY" scripts/jobboard.py recheck 2>&1 | tail -1)"
