"""speedyapply/2027-SWE-College-Jobs: US SWE internships, including off-cycle co-ops.

The repo publishes Markdown tables only (no JSON), so the README is parsed. Rows look like
`| <a href=...><strong>Company</strong></a> | Position | Location | [Salary |] <a href="apply">...</a> | 2d |`;
the Quant and FAANG+ tables carry a Salary column, "Other" does not. A README with no
parseable rows is reported as a failed run, so a layout change shows up as BLOCKED rather
than as an empty board.
"""

from __future__ import annotations

import html
import re
import time
import urllib.request

from ..filters import keep_job
from ..geo import best_place
from ..store import Job, link_id

URL = "https://raw.githubusercontent.com/speedyapply/2027-SWE-College-Jobs/main/README.md"
UA = "Mozilla/5.0 (compatible; codex-job-ops/1.0; personal job monitor)"
_TAG = re.compile(r"<[^>]+>")
_HREF = re.compile(r'href="([^"]+)"')
_AGE = re.compile(r"^(\d+)d$")


def _text(cell: str) -> str:
    return html.unescape(_TAG.sub("", cell)).strip()


def parse(markdown: str, now: int | None = None) -> list[Job]:
    now = int(time.time()) if now is None else now
    jobs = []
    for line in markdown.splitlines():
        if not line.startswith("| <a"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) not in (5, 6):
            continue
        company, title, location = _text(cells[0]), _text(cells[1]), _text(cells[2])
        link = _HREF.search(cells[-2])
        age = _AGE.match(cells[-1])
        if not (company and title and link):
            continue
        locations = [location] if location else []
        place = best_place(locations)
        jobs.append(Job(
            source="speedyapply", company=company, title=title, url=html.unescape(link.group(1)),
            locations=locations,
            date_posted=now - int(age.group(1)) * 86400 if age else None,
            tier=place.tier, distance_mi=place.distance_mi, place_label=place.display(),
        ))
    return jobs


def fetch(cfg) -> "object":
    from . import SourceResult

    try:
        request = urllib.request.Request(URL, headers={"User-Agent": UA})
        with urllib.request.urlopen(request, timeout=60) as response:
            markdown = response.read().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 - report, do not crash the refresh
        return SourceResult("speedyapply", False, [], 0, f"fetch failed: {exc}")
    rows = parse(markdown)
    if not rows:
        return SourceResult("speedyapply", False, [], 0, "README had no parseable job rows")
    seen: dict[str, Job] = {}
    for job in rows:
        if keep_job(job, cfg):
            seen.setdefault(link_id(job.url), job)
    return SourceResult("speedyapply", True, list(seen.values()), len(rows), "README tables")
