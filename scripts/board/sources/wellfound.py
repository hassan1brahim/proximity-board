"""Wellfound (formerly AngelList Talent) from its public role pages.

The API, search and job pages sit behind a Cloudflare Turnstile challenge, but the
SEO role pages (/role/<slug>?page=N, allowed by robots.txt) are served from
Cloudflare's cache with the listings embedded as Next.js Apollo state. Pages are
ranked by company, not date, so every page is swept; each company shows at most
three highlighted listings. A challenged or schema-changed first page marks the
source blocked.
"""

from __future__ import annotations

import json
import re
import time
import urllib.request

from ..filters import keep_job
from ..geo import best_place
from ..store import Job

ROLES = [
    "software-engineer",
    "backend-engineer",
    "full-stack-engineer",
    "frontend-engineer",
    "machine-learning-engineer",
    "data-scientist",
    "data-engineer",
]
URL = "https://wellfound.com/role/{}?page={}"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
PAGE_COUNT = re.compile(r'"pageCount":(\d+)')
MAX_PAGES = 200  # per role; software-engineer has ~130
DELAY_S = 0.5


def _get(url: str, timeout: int = 30) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


def _state(markup: str) -> dict:
    match = NEXT_DATA.search(markup)
    if not match:
        raise ValueError("challenge page" if "challenge-platform" in markup else "__NEXT_DATA__ missing")
    state = json.loads(match.group(1))["props"]["pageProps"].get("apolloState")
    if not isinstance(state, dict):
        raise ValueError("apolloState missing")
    return state.get("data", state)


def _listings(state: dict) -> list[tuple[dict, dict]]:
    """(listing, startup) pairs; a listing's company comes from the startup that highlights it."""
    pairs = []
    for key, startup in state.items():
        if not key.startswith("StartupResult"):
            continue
        for ref in startup.get("highlightedJobListings") or []:
            listing = state.get(ref.get("__ref", ""))
            if listing:
                pairs.append((listing, startup))
    return pairs


def _to_job(listing: dict, startup: dict, cfg) -> Job | None:
    locations = list(listing.get("locationNames") or [])
    if listing.get("remote"):
        remote_in = listing.get("acceptedRemoteLocationNames") or []
        locations += [f"Remote, {name}" for name in remote_in] or ["Remote"]
    place = best_place(locations)
    job_id, slug = listing.get("id"), listing.get("slug") or ""
    job = Job(
        source="wellfound",
        company=startup.get("name") or "",
        title=listing.get("title") or "",
        url=f"https://wellfound.com/jobs/{job_id}-{slug}",
        locations=locations,
        category=listing.get("primaryRoleTitle"),
        terms=["Internship"] if listing.get("jobType") == "internship" else [],
        date_posted=listing.get("liveStartAt"),
        tier=place.tier,
        distance_mi=place.distance_mi,
        place_label=place.display(),
        ats_vendor="wellfound",
        ats_requisition_id=str(job_id or ""),
    )
    if not job_id or not job.company or not job.title:
        return None
    return job if keep_job(job, cfg) else None


def fetch(cfg, *, sleep=time.sleep):
    from . import SourceResult

    seen: dict[str, tuple[dict, dict]] = {}
    pages = 0
    errors = []
    for role in ROLES:
        total = 1
        page = 1
        while page <= min(total, MAX_PAGES):
            try:
                markup = _get(URL.format(role, page))
                state = _state(markup)
            except Exception as exc:  # noqa: BLE001 - source health must retain the reason
                errors.append(f"{role} p{page}: {exc}")
                break
            if page == 1:
                match = PAGE_COUNT.search(markup)
                total = int(match.group(1)) if match else 1
            for listing, startup in _listings(state):
                seen.setdefault(str(listing.get("id")), (listing, startup))
            pages += 1
            page += 1
            sleep(DELAY_S)

    if not seen:
        reason = "; ".join(errors[:3]) or "role pages returned zero listings"
        return SourceResult("wellfound", False, [], 0, f"access/schema failure: {reason}")

    jobs = [job for listing, startup in seen.values() if (job := _to_job(listing, startup, cfg))]
    interns = sum(1 for listing, _ in seen.values() if listing.get("jobType") == "internship")
    note = f"{pages} cached role pages; {len(seen)} listings, {interns} internships"
    if errors:
        note += f"; {len(errors)} pages failed ({errors[0]})"  # "failed" stops removals on a partial read
    return SourceResult("wellfound", True, jobs, len(seen), note)
