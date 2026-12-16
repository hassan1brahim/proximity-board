"""We Work Remotely, from its public category RSS feeds.

Every listing is remote, so the feed's <region> decides the tier: US or worldwide
roles are Remote (US), region-locked ones (Europe Only, LATAM Only) are international.
Items are "Company: Title"; keep_job does the intern/cycle/discipline filtering.
A feed that fails or comes back empty marks the source blocked, not "no jobs".
"""

from __future__ import annotations

import html
import re
import urllib.request
from email.utils import parsedate_to_datetime

from ..filters import keep_job
from ..geo import TIER_INTL, TIER_REMOTE_US
from ..store import Job
from .ats import _plain

FEEDS = [
    "remote-programming-jobs",
    "remote-full-stack-programming-jobs",
    "remote-back-end-programming-jobs",
    "remote-front-end-programming-jobs",
]
URL = "https://weworkremotely.com/categories/{}.rss"
UA = "Mozilla/5.0 (compatible; codex-job-ops/1.0; personal job monitor)"
US_REGIONS = re.compile(r"^(usa|us|united states|north america|americas|anywhere in the world)\b", re.I)
ITEM = re.compile(r"<item>(.*?)</item>", re.S)


def _get(url: str, timeout: int = 30) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


def _tag(item: str, name: str) -> str:
    match = re.search(rf"<{name}>(.*?)</{name}>", item, re.S)
    return html.unescape(match.group(1)).strip() if match else ""


def _items(feed: str) -> list[dict]:
    return [
        {k: _tag(raw, k) for k in ("title", "region", "category", "guid", "pubDate", "description")}
        for raw in ITEM.findall(feed)
    ]


def _to_job(raw: dict, cfg) -> Job | None:
    company, sep, title = raw["title"].partition(": ")
    if not sep or not raw["guid"]:
        return None
    region = raw["region"] or "Anywhere in the World"
    us = bool(US_REGIONS.match(region))
    try:
        posted = int(parsedate_to_datetime(raw["pubDate"]).timestamp())
    except (TypeError, ValueError):
        posted = None
    job = Job(
        source="weworkremotely",
        company=company.strip(),
        title=title.strip(),
        url=raw["guid"],
        locations=[f"Remote ({region})"],
        category=raw["category"] or None,
        date_posted=posted,
        tier=TIER_REMOTE_US if us else TIER_INTL,
        place_label="Remote (US)" if us else f"Remote ({region})",
        description=_plain(raw["description"]),
    )
    return job if keep_job(job, cfg) else None


def fetch(cfg):
    from . import SourceResult

    seen: dict[str, dict] = {}
    failed = []
    for name in FEEDS:
        try:
            for raw in _items(_get(URL.format(name))):
                seen.setdefault(raw["guid"], raw)
        except Exception as exc:  # noqa: BLE001 - source health must retain the reason
            failed.append(f"{name}: {exc}")
    if not seen:
        reason = "; ".join(failed) or "feeds returned zero items; possible block or format change"
        return SourceResult("weworkremotely", False, [], 0, reason)

    jobs = [job for raw in seen.values() if (job := _to_job(raw, cfg))]
    note = f"{len(FEEDS) - len(failed)}/{len(FEEDS)} RSS feeds; {len(seen)} items"
    if failed:
        note += f"; failed {', '.join(f.split(':')[0] for f in failed)}"
    return SourceResult("weworkremotely", True, jobs, len(seen), note)
