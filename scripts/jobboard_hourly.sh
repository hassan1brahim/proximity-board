#!/bin/bash
# Hourly discovery, including a capped and throttled LinkedIn pass.
set -uo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
# Homebrew Python (OpenSSL 3): the system LibreSSL 2.8 fails TLS with some career sites (Bloomberg, Lenovo).
PY="${JOBBOARD_PYTHON:-/opt/homebrew/bin/python3}"
[ -x "$PY" ] || PY=/usr/bin/python3
cd "$REPO" || exit 1

echo "=== $(date '+%Y-%m-%d %H:%M:%S') jobboard hourly ==="
"$PY" scripts/jobboard.py refresh --sources ats career_pages f500 simplify vansh speedyapply yc weworkremotely linkedin --linkedin-mode fast || echo "refresh failed"
"$PY" scripts/jobboard.py autoqueue --limit 5 --min-score 78 --tier 3 --max-age-hours 2 || echo "autoqueue failed"
"$PY" scripts/jobboard.py health || echo "health failed"
"$PY" scripts/jobboard.py render || echo "render failed"
"$PY" scripts/jobboard.py notify --tier 3 || echo "notify failed"
echo "=== done $(date '+%H:%M:%S') ==="
