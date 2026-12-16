"""Handshake, imported by hand.

Handshake has no public feed and its terms forbid scraping, so nothing here touches
it. When the user asks, Claude reads his own Handshake search in his logged-in Chrome
and writes the results to data/handshake.json (gitignored); this source loads that
file. See modes/handshake.md. No file means the source is simply idle.
"""

from __future__ import annotations

import json
import time

from ..filters import keep_job
from ..geo import best_place
from ..store import ROOT, Job

IMPORT_PATH = ROOT / "data" / "handshake.json"
STALE_DAYS = 14


def _to_job(raw: dict, cfg) -> Job | None:
    locations = [x for x in (raw.get("locations") or []) if x]
    if raw.get("remote"):
        locations.append("Remote")
    place = best_place(locations)
    job = Job(
        source="handshake",
        company=(raw.get("company") or "").strip(),
        title=(raw.get("title") or "").strip(),
        url=(raw.get("url") or "").strip(),
        locations=locations,
        category=raw.get("category"),
        terms=[raw["job_type"]] if raw.get("job_type") else [],
        date_posted=raw.get("posted_at"),
        tier=place.tier,
        distance_mi=place.distance_mi,
        place_label=place.display(),
        description=raw.get("description"),
        ats_vendor="handshake",
        ats_requisition_id=str(raw.get("id") or ""),
    )
    if not job.company or not job.title or not job.url:
        return None
    return job if keep_job(job, cfg) else None


def fetch(cfg, path=IMPORT_PATH):
    from . import SourceResult

    if not path.exists():
        return SourceResult("handshake", True, [], 0, "no import yet (on demand via Chrome)")
    data = json.loads(path.read_text())
    rows = data.get("jobs") or []
    age_days = (time.time() - float(data.get("imported_at") or 0)) / 86400
    jobs = [job for raw in rows if (job := _to_job(raw, cfg))]
    note = f"import of {data.get('imported_on', '?')}; {len(rows)} postings"
    if age_days > STALE_DAYS:
        note += f"; {int(age_days)} days old, ask for a fresh import"
    return SourceResult("handshake", True, jobs, len(rows), note)
