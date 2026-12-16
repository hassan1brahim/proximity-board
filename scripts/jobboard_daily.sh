#!/bin/bash
# Daily board run: pull sources, fetch descriptions for the closest jobs, notify.
# Kept as a shell script rather than three launchd jobs so the order is guaranteed
# and a failure in one step does not silently skip the notification.
set -uo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
# Homebrew Python (OpenSSL 3): the system LibreSSL 2.8 fails TLS with some career sites (Bloomberg, Lenovo).
PY="${JOBBOARD_PYTHON:-/opt/homebrew/bin/python3}"
[ -x "$PY" ] || PY=/usr/bin/python3
cd "$REPO" || exit 1

echo "=== $(date '+%Y-%m-%d %H:%M:%S') jobboard daily ==="

# Probe a slice of name-only companies for Greenhouse/Lever/Ashby boards first, so
# any board found is polled by this same refresh. Misses are retried monthly.
"$PY" scripts/jobboard.py discover-boards --limit 200 || echo "discover-boards failed"

# Workday/SmartRecruiters have their own two-hour sweep; do not duplicate it here.
# jobspy (Indeed) records itself as blocked if its venv is missing. YC and We Work
# Remotely run hourly (1-4 requests); Wellfound stays here: ~230 pages, and it has blocked us before.
"$PY" scripts/jobboard.py refresh --sources ats simplify vansh speedyapply linkedin wellfound jobspy || echo "refresh failed"

# Descriptions only for jobs posted in the last week and not yet applied to.
# NJ/NY/remote first, then a smaller rest-of-U.S. batch so
# tier 3 adds capacity instead of taking NY's slots. Rate limited, so this is
# the slow step: roughly one job every 2-4 seconds.
"$PY" scripts/jobboard.py describe --limit 40 --tier 2 || echo "describe failed"
"$PY" scripts/jobboard.py describe --limit 20 --tier 3 || echo "describe failed"

"$PY" scripts/jobboard.py check-urls --limit 30 --older-than 24 || echo "URL check failed"

"$PY" scripts/jobboard.py render || echo "render failed"

# Notify last, so the banner only fires once the board behind it is current.
"$PY" scripts/jobboard.py notify --tier 3 || echo "notify failed"

echo "=== done $(date '+%H:%M:%S') ==="
