"""Direct company job-board discovery.

Board identifiers are learned from URLs already in the local database.  This
turns aggregator discoveries into company-level monitors; `config/companies.json`
adds big employers no aggregator links to (see career_sites.py).
"""

from __future__ import annotations

import html
import json
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

from ..filters import keep_job
from ..geo import best_place
from ..store import DB_PATH, ROOT, Job, link_id
from .career_sites import FETCHERS as CAREER_SITE_FETCHERS, load_companies

UA = "codex-job-ops/1.0 (personal job monitor)"


def _json(url: str, timeout: int = 30):
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _timestamp(value) -> int | None:
    if not value:
        return None
    if isinstance(value, (int, float)):
        value = value / 1000 if value > 10_000_000_000 else value
        return int(value)
    try:
        return int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp())
    except (ValueError, TypeError):
        return None


def _plain(markup: str | None) -> str | None:
    if not markup:
        return None
    text = html.unescape(markup)
    text = re.sub(r"<\s*(?:br|/p|/li|/div|/h\d)\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip() or None


def discover_boards(db_path=DB_PATH) -> dict[tuple[str, str, str], str]:
    """Return boards learned from known US posting URLs.

    A board is enrolled only after an aggregator has shown a US posting from it
    (tier 0-3). This broadens first-party coverage without crawling
    international-only boards. Workday tokens encode host/tenant/site.
    """
    if not db_path.exists():
        return {}
    conn = sqlite3.connect(db_path)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
    where = "WHERE url <> '' AND tier <= 3" if "tier" in columns else "WHERE url <> ''"
    rows = conn.execute(f"SELECT company, url FROM jobs {where}").fetchall()
    conn.close()
    boards: dict[tuple[str, str, str], str] = {}
    for company, url in rows:
        parsed = urlparse(url)
        host = parsed.netloc.lower()
        parts = [urllib.parse.unquote(p) for p in parsed.path.split("/") if p]
        if not parts:
            continue
        if "greenhouse.io" in host:
            token = parts[0]
            if token == "embed":
                # boards.greenhouse.io/embed/job_app is a shared application widget path
                # used by every Greenhouse tenant; the board slug rides in ?for=, not the
                # path. Without it (older widget links carry only a numeric job ?token=)
                # there is no board to learn from this URL.
                slug = urllib.parse.parse_qs(parsed.query).get("for", [None])[0]
                if not slug:
                    continue
                token = slug
            boards.setdefault(("greenhouse", "eu" if ".eu." in host else "global", token), company)
        elif host in {"jobs.lever.co", "jobs.eu.lever.co"}:
            boards.setdefault(("lever", "eu" if host.startswith("jobs.eu") else "global", parts[0]), company)
        elif host == "jobs.ashbyhq.com":
            boards.setdefault(("ashby", "global", parts[0]), company)
        elif re.search(r"\.(?:wd\d+\.myworkdayjobs|myworkdaysite)\.com$", host):
            if "myworkdaysite.com" in host:
                if len(parts) < 3 or parts[0].lower() != "recruiting":
                    continue
                tenant, site = parts[1], parts[2]
            else:
                tenant = host.split(".", 1)[0]
                clean = [
                    p for p in parts
                    if not re.fullmatch(r"[a-z]{2}(?:-[a-z]{2})?", p, flags=re.I)
                ]
                # "/job/<place>/<title>" links have no site segment; "job" is not a site.
                if not clean or clean[0].lower() in {"job", "details", "login", "apply"}:
                    continue
                site = clean[0]
            token = "|".join((host, tenant, site))
            boards.setdefault(("workday", "us", token), company)
        elif host == "jobs.smartrecruiters.com" and parts:
            boards.setdefault(("smartrecruiters", "us", parts[0]), company)
        elif host.endswith(".oraclecloud.com") and "sites" in parts[:-1]:
            site = parts[parts.index("sites") + 1]
            boards.setdefault(("oracle", "us", f"{host}|{site}"), company)
    return boards


def _relative_posted(value: str | None) -> int | None:
    """Translate Workday's human posting age into a conservative timestamp."""
    if not value:
        return None
    now = datetime.now(timezone.utc)
    text = value.strip()
    if re.search(r"posted\s+today", text, re.I):
        return int(now.timestamp())
    match = re.search(r"posted\s+(\d+)\+?\s+days?\s+ago", text, re.I)
    if match:
        return int((now - timedelta(days=int(match.group(1)))).timestamp())
    for fmt in ("Posted %B %d, %Y", "Posted %b %d, %Y"):
        try:
            return int(datetime.strptime(text, fmt).replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            pass
    return None


def _post_json(url: str, payload: dict, timeout: int = 30):
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"User-Agent": UA, "Accept": "application/json", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _greenhouse(token: str, company: str, region: str) -> list[Job]:
    host = "boards-api.greenhouse.io"
    data = _json(f"https://{host}/v1/boards/{urllib.parse.quote(token)}/jobs?content=true")
    jobs = []
    for raw in data.get("jobs", []):
        location = (raw.get("location") or {}).get("name") or ""
        place = best_place([location] if location else [])
        jobs.append(Job(
            source="ats", company=raw.get("company_name") or company,
            title=raw.get("title") or "", url=raw.get("absolute_url") or "",
            locations=[location] if location else [], terms=[],
            date_posted=_timestamp(raw.get("first_published") or raw.get("updated_at")),
            tier=place.tier, distance_mi=place.distance_mi, place_label=place.display(),
            description=_plain(raw.get("content")), ats_vendor="greenhouse",
            ats_board=token, ats_requisition_id=str(raw.get("id") or ""),
        ))
    return jobs


def _lever(token: str, company: str, region: str) -> list[Job]:
    host = "api.eu.lever.co" if region == "eu" else "api.lever.co"
    data = _json(f"https://{host}/v0/postings/{urllib.parse.quote(token)}?mode=json")
    jobs = []
    for raw in data:
        categories = raw.get("categories") or {}
        locations = categories.get("allLocations") or []
        if not locations and categories.get("location"):
            locations = [categories["location"]]
        place = best_place(locations)
        jobs.append(Job(
            source="ats", company=company, title=raw.get("text") or "",
            url=raw.get("hostedUrl") or raw.get("applyUrl") or "", locations=locations,
            category=categories.get("team"), terms=[categories.get("commitment") or ""],
            date_posted=None, tier=place.tier, distance_mi=place.distance_mi,
            place_label=place.display(), description=(raw.get("descriptionPlain") or "").strip() or None,
            ats_vendor="lever", ats_board=token, ats_requisition_id=str(raw.get("id") or ""),
        ))
    return jobs


def _ashby(token: str, company: str, region: str) -> list[Job]:
    data = _json(f"https://api.ashbyhq.com/posting-api/job-board/{urllib.parse.quote(token)}")
    jobs = []
    for raw in data.get("jobs", []):
        if raw.get("isListed") is False:
            continue
        locations = [raw.get("location") or ""]
        locations += [x.get("location") or "" for x in raw.get("secondaryLocations") or []]
        locations = [x for x in locations if x]
        if raw.get("isRemote") and not any("remote" in x.lower() for x in locations):
            locations.insert(0, "Remote (US)")
        place = best_place(locations)
        jobs.append(Job(
            source="ats", company=company, title=raw.get("title") or "",
            url=raw.get("jobUrl") or raw.get("applyUrl") or "", locations=locations,
            category=raw.get("department") or raw.get("team"),
            terms=[raw.get("employmentType") or ""], date_posted=_timestamp(raw.get("publishedAt")),
            tier=place.tier, distance_mi=place.distance_mi, place_label=place.display(),
            description=(raw.get("descriptionPlain") or "").strip() or _plain(raw.get("descriptionHtml")),
            ats_vendor="ashby", ats_board=token, ats_requisition_id=str(raw.get("id") or ""),
        ))
    return jobs


class Throttled(Exception):
    """The vendor kept answering 429; its remaining boards wait for the next run."""


class _Pacer:
    """Process-wide pacing for one vendor. Workday throttles per IP across every
    tenant, so parallel tenants must share one request budget."""

    def __init__(self, gap: float, cooldowns=(30, 90), trip_after: int = 8):
        self.gap, self.cooldowns, self.trip_after = gap, cooldowns, trip_after
        self.reset()

    def reset(self):
        self.lock = threading.Lock()
        self.next_at = 0.0
        self.strikes = 0
        self.tripped = False

    def wait(self):
        if self.tripped:
            raise Throttled("throttled (429); skipped this run")
        with self.lock:
            now = time.monotonic()
            at = max(now, self.next_at)
            self.next_at = at + self.gap
        time.sleep(max(0.0, at - now))

    def ok(self):
        self.strikes = 0

    def refused(self):
        with self.lock:
            self.strikes += 1
            if self.strikes >= self.trip_after:
                self.tripped = True
            pause = self.cooldowns[min(self.strikes, len(self.cooldowns)) - 1]
            self.next_at = max(self.next_at, time.monotonic() + pause)


WORKDAY_PACER = _Pacer(gap=0.35)


def _workday_post(endpoint: str, payload: dict, pacer: _Pacer = WORKDAY_PACER):
    for attempt in range(3):
        pacer.wait()
        try:
            data = _post_json(endpoint, payload)
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == 2:
                raise
            pacer.refused()
            continue
        pacer.ok()
        return data
    raise AssertionError("unreachable")


def _workday_search(token: str, company: str, region: str, text: str, cap: int = 300,
                    facets: dict | None = None) -> list[Job]:
    host, tenant, site = token.split("|", 2)
    endpoint = f"https://{host}/wday/cxs/{urllib.parse.quote(tenant)}/{urllib.parse.quote(site)}/jobs"
    jobs: list[Job] = []
    offset = 0
    while offset < cap:
        data = _workday_post(endpoint, {
            "appliedFacets": facets or {}, "limit": 20, "offset": offset, "searchText": text,
        })
        rows = data.get("jobPostings") or []
        if not rows:
            break
        for raw in rows:
            path = raw.get("externalPath") or ""
            location = raw.get("locationsText") or ""
            place = best_place([location] if location else [])
            jobs.append(Job(
                source="ats", company=company, title=raw.get("title") or "",
                url=f"https://{host}/{urllib.parse.quote(site)}{path}",
                locations=[location] if location else [], terms=[],
                date_posted=_relative_posted(raw.get("postedOn")),
                tier=place.tier, distance_mi=place.distance_mi, place_label=place.display(),
                ats_vendor="workday", ats_board=token,
                ats_requisition_id=str((raw.get("bulletFields") or [path.rsplit("_", 1)[-1]])[0]),
            ))
        offset += len(rows)
        if offset >= int(data.get("total") or 0):
            break
    return jobs


def _smartrecruiters_search(token: str, company: str, region: str, text: str,
                            cap: int = 1000) -> list[Job]:
    jobs: list[Job] = []
    offset = 0
    while offset < cap:
        query = urllib.parse.urlencode({"q": text, "limit": 100, "offset": offset})
        data = _json(f"https://api.smartrecruiters.com/v1/companies/{urllib.parse.quote(token)}/postings?{query}")
        rows = data.get("content") or []
        if not rows:
            break
        for raw in rows:
            location = raw.get("location") or {}
            if str(location.get("country") or "").lower() not in {"us", "usa", "united states"}:
                continue
            location_text = location.get("fullLocation") or ", ".join(
                x for x in (location.get("city"), location.get("region")) if x
            )
            if location.get("remote"):
                location_text = f"Remote (US); {location_text}" if location_text else "Remote (US)"
            place = best_place([location_text] if location_text else [])
            identifier = str(raw.get("id") or raw.get("uuid") or "")
            jobs.append(Job(
                source="ats", company=(raw.get("company") or {}).get("name") or company,
                title=raw.get("name") or "",
                url=f"https://jobs.smartrecruiters.com/{token}/{identifier}",
                locations=[location_text] if location_text else [],
                category=(raw.get("department") or {}).get("label"),
                terms=[(raw.get("typeOfEmployment") or {}).get("label") or ""],
                date_posted=_timestamp(raw.get("releasedDate")),
                tier=place.tier, distance_mi=place.distance_mi, place_label=place.display(),
                ats_vendor="smartrecruiters", ats_board=token, ats_requisition_id=identifier,
            ))
        offset += len(rows)
        if offset >= int(data.get("totalFound") or 0):
            break
    return jobs


# Workday and SmartRecruiters only return what the search text matches; Greenhouse,
# Lever and Ashby return whole boards. One search per recruiting lane; the extra lanes
# are capped because these searches also match description text.
SEARCH_TEXTS = (("intern", 1000), ("co-op", 200))
# Workday pages 20 at a time and ranks by relevance; past 300 it is "internal"/"international" noise.
WORKDAY_SEARCH_TEXTS = (("intern", 300), ("co-op", 100))


def _searched(search, token: str, company: str, region: str, texts=SEARCH_TEXTS) -> list[Job]:
    jobs: dict[str, Job] = {}
    for text, cap in texts:
        for job in search(token, company, region, text, cap):
            jobs.setdefault(job.url, job)
    return list(jobs.values())


WORKDAY_FACETS_PATH = DB_PATH.parent / "workday_facets.json"
WORKDAY_FACETS_TTL = 7 * 86400
INTERN_FACET = re.compile(r"\b(intern(ship)?s?|co-?op|student|university|early career|summer)\b", re.I)
_facet_lock = threading.Lock()
_facet_cache: dict | None = None


def _intern_facets(data: dict) -> dict[str, list[str]]:
    """Filter values like "Intern" / "Co-op" / "Student" from a Workday response's facets."""
    picked: dict[str, list[str]] = {}
    counts: dict[str, int] = {}

    def walk(facets):
        for facet in facets or []:
            param = facet.get("facetParameter") or ""
            for value in facet.get("values") or []:
                if value.get("values"):  # nested group (e.g. locations)
                    walk([value])
                    continue
                if "location" in param.lower():
                    continue
                if value.get("id") and INTERN_FACET.search(value.get("descriptor") or ""):
                    picked.setdefault(param, []).append(value["id"])
                    counts[param] = counts.get(param, 0) + int(value.get("count") or 0)

    walk(data.get("facets"))
    if not picked:
        return {}
    # Different filters AND together; one filter's values OR. Use the single widest filter.
    best = max(picked, key=lambda param: counts.get(param, 0))
    return {best: picked[best]}


def _facets_for(token: str, endpoint: str) -> dict[str, list[str]]:
    """Cached per tenant for a week; {} means the site has no internship filter."""
    global _facet_cache
    with _facet_lock:
        if _facet_cache is None:
            try:
                _facet_cache = json.loads(WORKDAY_FACETS_PATH.read_text())
            except (OSError, ValueError):
                _facet_cache = {}
        hit = _facet_cache.get(token)
    if hit and time.time() - hit.get("at", 0) < WORKDAY_FACETS_TTL:
        return hit["facets"]
    data = _workday_post(endpoint, {"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""})
    facets = _intern_facets(data)
    with _facet_lock:
        _facet_cache[token] = {"at": int(time.time()), "facets": facets}
        try:
            WORKDAY_FACETS_PATH.write_text(json.dumps(_facet_cache, indent=1, sort_keys=True))
        except OSError:
            pass
    return facets


def _workday(token: str, company: str, region: str) -> list[Job]:
    host, tenant, site = token.split("|", 2)
    endpoint = f"https://{host}/wday/cxs/{urllib.parse.quote(tenant)}/{urllib.parse.quote(site)}/jobs"
    facets = _facets_for(token, endpoint)
    if facets:
        # Only the internship/co-op/student postings, every page of them: far fewer requests.
        return _workday_search(token, company, region, "", cap=1000, facets=facets)
    return _searched(_workday_search, token, company, region, WORKDAY_SEARCH_TEXTS)


def _smartrecruiters(token: str, company: str, region: str) -> list[Job]:
    return _searched(_smartrecruiters_search, token, company, region)


FETCHERS = {
    "greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby,
    "workday": _workday, "smartrecruiters": _smartrecruiters,
    **CAREER_SITE_FETCHERS,
}


# Three tries per board within a run; whatever still fails waits for the next run.
RETRY_WAITS = (3, 10, None)


def _transient(exc: Exception) -> bool:
    """Network blips, rate limits and 5xx are worth retrying; a 403/404 will not change."""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code == 429 or exc.code >= 500
    return isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError, OSError))


BOARDS_PATH = ROOT / "config" / "boards.json"


def learned_boards(db_path=DB_PATH) -> dict[tuple[str, str, str], str]:
    """Boards learned on the user's Mac: from posting URLs plus `discover-boards` probes."""
    boards = discover_boards(db_path)
    if db_path.exists():
        from ..discover import found_boards

        probe_conn = sqlite3.connect(db_path)
        for key, company in found_boards(probe_conn).items():
            boards.setdefault(key, company)
        probe_conn.close()
    return boards


def export_boards(path: Path = BOARDS_PATH, db_path=DB_PATH) -> int:
    """Commit-friendly copy of the learned boards, so a clone without the DB scans them too."""
    rows = sorted(
        ({"vendor": v, "region": r, "board": t, "company": c} for (v, r, t), c in learned_boards(db_path).items()),
        key=lambda x: (x["vendor"], x["board"].lower()),
    )
    path.write_text(json.dumps({"generated": time.strftime("%Y-%m-%d"), "boards": rows}, indent=1) + "\n")
    return len(rows)


def committed_boards(path: Path = BOARDS_PATH) -> dict[tuple[str, str, str], str]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    return {(b["vendor"], b["region"], b["board"]): b["company"] for b in data.get("boards", [])}


def _fetch_vendors(cfg, vendors: set[str], name: str) -> "object":
    from . import SourceResult

    boards = learned_boards()
    # The exported copy covers clones without the DB, and boards the DB has since lost.
    for key, company in committed_boards().items():
        boards.setdefault(key, company)
    # Companies listed by hand are watched even before any aggregator shows them.
    for entry in load_companies():
        region = "global" if entry["vendor"] in {"greenhouse", "lever", "ashby"} else "us"
        boards.setdefault((entry["vendor"], region, entry["board"]), entry["company"])
    from .f500 import owned_boards

    owned = owned_boards()  # Fortune 500 boards run in the f500 source, with health tracking
    boards = {key: company for key, company in boards.items()
              if key[0] in vendors and (key[0], key[2]) not in owned}
    seen: dict[str, Job] = {}
    errors = []
    successful_boards: set[tuple[str, str]] = set()
    fetched = 0

    def fetch_one(item):
        (vendor, region, token), company = item
        for attempt, wait in enumerate(RETRY_WAITS):
            try:
                return vendor, token, FETCHERS[vendor](token, company, region), None
            except Exception as exc:  # one tenant must not stop all direct feeds
                if wait is None or not _transient(exc):
                    return vendor, token, None, exc
                time.sleep(wait)

    items = sorted(boards.items())
    # Different companies are independent. A small pool keeps the daily sweep
    # practical without sending concurrent requests to any single tenant.
    workers = 8 if name == "career_pages" else 4
    with ThreadPoolExecutor(max_workers=workers) as executor:
        results = executor.map(fetch_one, items)
        results = list(results)
        for vendor, token, rows, error in results:
            if error is not None:
                errors.append(f"{vendor}:{token}: {error}")
                continue
            assert rows is not None
            successful_boards.add((vendor, token))
            fetched += len(rows)
            for job in rows:
                if job.company and job.title and job.url and keep_job(job, cfg):
                    seen.setdefault(link_id(job.url), job)
    from .. import health

    outcomes = [health.Outcome(v, t, company, region, None if rows is None else len(rows), error)
                for ((v, region, t), company), (_, _, rows, error) in zip(items, results)]
    health.record(name, outcomes)
    ok = bool(seen) or not errors
    throttled = sum(1 for e in errors if "throttled (429)" in e)
    failed = [e for e in errors if "throttled (429)" not in e]
    note = f"{len(boards) - len(errors)}/{len(boards)} boards"
    if throttled:
        note += f"; {throttled} skipped (workday throttled)"
    if failed:
        note += f"; {len(failed)} failed; first: {failed[0][:120]}"
    return SourceResult(name, ok, list(seen.values()), fetched, note, successful_boards)


def fetch(cfg) -> "object":
    """Fast direct feeds, safe to poll with the hourly discovery loop."""
    return _fetch_vendors(cfg, {"greenhouse", "lever", "ashby"}, "ats")


def fetch_career_pages(cfg) -> "object":
    """Broader company career pages (Workday, SmartRecruiters, big-company sites)."""
    WORKDAY_PACER.reset()
    return _fetch_vendors(cfg, {"workday", "smartrecruiters", *CAREER_SITE_FETCHERS}, "career_pages")
