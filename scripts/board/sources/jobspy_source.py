"""Indeed (and optionally Glassdoor) through JobSpy.

JobSpy needs Python 3.10+ and pandas, so it runs in its own virtualenv as a
subprocess and the board keeps running on the system Python. Indeed carries the
long tail Simplify misses: small local employers that never post to GitHub lists.
Glassdoor is off by default because it mirrors Indeed's results and gives no
direct employer link; Google Jobs and ZipRecruiter refuse unproxied requests.

Setup once:
    /opt/homebrew/bin/python3 -m venv ~/.codex-job-ops/jobspy-venv
    ~/.codex-job-ops/jobspy-venv/bin/pip install python-jobspy
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

from ..config import board_config
from ..filters import keep_job
from ..geo import best_place
from ..store import Job, link_id

PYTHON = Path(os.environ.get(
    "JOBSPY_PYTHON", Path.home() / ".codex-job-ops" / "jobspy-venv" / "bin" / "python"))
RUNNER = Path(__file__).with_name("jobspy_runner.py")
SITES = os.environ.get("JOBSPY_SITES", "indeed").split(",")



def _locations() -> list[tuple[str, int | None]]:
    """Search locations from config/board.json ("jobspy_locations": [["City, ST", miles], ...])."""
    configured = board_config().get("jobspy_locations") or []
    places = [(str(name), int(miles) if miles else None) for name, miles in configured]
    return places + [("United States", None)]


TERMS = [
    "software engineer intern", "software developer intern", "machine learning intern",
    "data science intern", "AI engineer intern", "data engineer intern",
    "software engineer co-op",
]


def _queries() -> list[dict]:
    out = []
    for location, distance in _locations():
        for term in TERMS:
            query = {"term": term, "location": location}
            if distance:
                query["distance"] = distance
            out.append(query)
    return out


def _posted(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return int(datetime.fromisoformat(value[:10]).timestamp())
    except ValueError:
        return None


def to_job(raw: dict) -> Job | None:
    company, title = (raw.get("company") or "").strip(), (raw.get("title") or "").strip()
    # The employer's own link dedupes against ATS feeds; Indeed's viewjob link is the fallback.
    url = raw.get("direct") or raw.get("url") or ""
    if not (company and title and url):
        return None
    locations = [raw["location"]] if raw.get("location") else []
    if raw.get("remote"):
        locations.append("Remote in USA")
    place = best_place(locations)
    return Job(
        source="jobspy", company=company, title=title, url=url, locations=locations,
        date_posted=_posted(raw.get("posted")), tier=place.tier, distance_mi=place.distance_mi,
        place_label=place.display(), description=raw.get("description") or None,
    )


def fetch(cfg) -> "object":
    from . import SourceResult

    if not PYTHON.exists():
        return SourceResult("jobspy", False, [], 0,
                            f"JobSpy interpreter missing at {PYTHON}; see scripts/board/sources/jobspy_source.py")
    spec = {"queries": _queries(), "sites": SITES, "hours_old": 72, "results": 50}
    try:
        # -I keeps the runner's own directory off sys.path, so `import jobspy` is the library.
        proc = subprocess.run([str(PYTHON), "-I", str(RUNNER)], input=json.dumps(spec),
                              capture_output=True, text=True, timeout=900)
        data = json.loads(proc.stdout or "{}")
    except (subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        return SourceResult("jobspy", False, [], 0, f"runner failed: {exc}"[:200])
    rows = data.get("rows") or []
    errors = data.get("errors") or []
    seen: dict[str, Job] = {}
    for raw in rows:
        job = to_job(raw)
        if job and keep_job(job, cfg):
            seen.setdefault(link_id(job.url), job)
    if not rows and (errors or proc.returncode):
        reason = errors[0] if errors else (proc.stderr or "").strip()[-200:]
        return SourceResult("jobspy", False, [], 0, f"no rows; {reason}")
    note = f"{','.join(SITES)}: {len(spec['queries']) - len(errors)}/{len(spec['queries'])} queries"
    if errors:
        note += f"; first error: {errors[0]}"
    return SourceResult("jobspy", True, list(seen.values()), len(rows), note)
