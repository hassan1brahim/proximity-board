"""Scanners for big-company career sites the classic ATS feeds miss.

Banks and large tech firms mostly sit on Oracle Recruiting Cloud, Eightfold,
Phenom or iCIMS Jibe, or run their own site (Amazon, Bank of America, Goldman,
Google, Apple, Meta). Boards
are listed in `config/companies.json`; each scanner searches for internships
and leaves the role/location decision to `keep_job`.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from ..filters import INTERN_WORDS
from ..geo import best_place
from ..store import DB_PATH, Job

ROOT = Path(__file__).resolve().parents[3]
COMPANIES_PATH = ROOT / "config" / "companies.json"
COMPANIES_EXAMPLE = ROOT / "config" / "companies.example.json"
# These sites reject the plain monitor UA that the open ATS APIs accept.
BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126 Safari/537.36")
MAX_ROWS = 600


def _request(url: str, payload: dict | None = None, timeout: int = 30, *,
             page: bool = False, limit: int | None = None) -> str:
    """GET (or POST JSON). `page` sends browser navigation headers, which Meta
    requires; `limit` stops reading after that many bytes."""
    headers = {"User-Agent": BROWSER_UA, "Accept": "application/json, text/html;q=0.9"}
    if page:
        headers.update({"Accept": "text/html,application/xml", "Accept-Language": "en-US,en;q=0.9",
                        "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "none",
                        "Sec-Fetch-Dest": "document"})
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    for wait in (5, 20, None):
        request = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read(limit).decode("utf-8", "ignore")
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or wait is None:
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")


def _json(url: str, payload: dict | None = None):
    return json.loads(_request(url, payload))


def _iso(value) -> int | None:
    if not value:
        return None
    text = str(value).strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return int(datetime.strptime(text[:10], fmt).replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            pass
    try:
        return int(datetime.fromisoformat(text.replace("Z", "+00:00").replace("+0000", "+00:00"))
                   .timestamp())
    except ValueError:
        return None


def _job(vendor: str, board: str, company: str, title: str, url: str, locations: list[str],
         posted: int | None, req_id, category: str | None = None) -> Job:
    locations = [x for x in locations if x]
    place = best_place(locations)
    return Job(
        source="ats", company=company, title=(title or "").strip(), url=url,
        locations=locations, category=category, terms=[], date_posted=posted,
        tier=place.tier, distance_mi=place.distance_mi, place_label=place.display(),
        ats_vendor=vendor, ats_board=board, ats_requisition_id=str(req_id or ""),
    )


def load_companies(path: Path = COMPANIES_PATH) -> list[dict]:
    if not path.exists() and path == COMPANIES_PATH:
        path = COMPANIES_EXAMPLE
    if not path.exists():
        return []
    return json.loads(path.read_text()).get("companies", [])


def _oracle(token: str, company: str, region: str) -> list[Job]:
    """Oracle Recruiting Cloud. Token: `host|siteNumber`."""
    host, site = token.split("|", 1)
    seen: dict[str, Job] = {}
    # "intern" stems to "internal" and matches everything; banks say "summer analyst".
    for keyword in ("internship", "summer analyst", "co-op"):
        offset = 0
        while offset < MAX_ROWS:
            finder = (f'findReqs;siteNumber={site},keyword="{keyword}",limit=100,offset={offset},'
                      "sortBy=POSTING_DATES_DESC")
            url = (f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
                   f"?onlyData=true&expand=requisitionList.secondaryLocations"
                   f"&finder={urllib.parse.quote(finder, safe=';=,')}")
            items = _json(url).get("items") or [{}]
            rows = items[0].get("requisitionList") or []
            for raw in rows:
                locations = [raw.get("PrimaryLocation") or ""]
                locations += [x.get("Name") or "" for x in raw.get("secondaryLocations") or []]
                seen.setdefault(str(raw.get("Id")), _job(
                    "oracle", token, company, raw.get("Title"),
                    f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{raw.get('Id')}",
                    locations, _iso(raw.get("PostedDate")), raw.get("Id"),
                    raw.get("JobFamily"),
                ))
            offset += len(rows)
            if not rows or offset >= int(items[0].get("TotalJobsCount") or 0):
                break
    return list(seen.values())


def _eightfold(token: str, company: str, region: str, keyword: str = "intern") -> list[Job]:
    """Eightfold search. Token: `host|domain`. Older tenants (Netflix) only serve
    the v2 API, so fall back to it when the PCSX search is refused."""
    host, domain = token.split("|", 1)
    try:
        return _eightfold_pages(host, domain, token, company, "pcsx", keyword)
    except urllib.error.HTTPError as exc:
        if exc.code != 403:
            raise
        return _eightfold_pages(host, domain, token, company, "v2", keyword)


def _eightfold_location(text: str) -> str:
    # Northrop writes "United States-California-Manhattan Beach".
    parts = text.split("-")
    if len(parts) >= 3 and parts[0].strip() in {"United States", "USA", "US"}:
        return f"{'-'.join(parts[2:]).strip()}, {parts[1].strip()}"
    return text


def _eightfold_pages(host: str, domain: str, token: str, company: str, api: str,
                     keyword: str) -> list[Job]:
    jobs: list[Job] = []
    start = 0
    while start < MAX_ROWS:
        if api == "pcsx":
            query = urllib.parse.urlencode({"domain": domain, "query": keyword, "location": "",
                                            "start": start, "sort_by": "timestamp"})
            data = _json(f"https://{host}/api/pcsx/search?{query}").get("data") or {}
        else:
            query = urllib.parse.urlencode({"domain": domain, "query": keyword, "start": start,
                                            "num": 100, "sort_by": "timestamp"})
            data = _json(f"https://{host}/api/apply/v2/jobs?{query}")
        rows = data.get("positions") or []
        for raw in rows:
            path = (raw.get("positionUrl") or raw.get("canonicalPositionUrl")
                    or f"/careers/job/{raw.get('id')}")
            locations = list(raw.get("locations") or [raw.get("location") or ""])
            jobs.append(_job(
                "eightfold", token, company, raw.get("name"),
                path if path.startswith("http") else f"https://{host}{path}",
                [_eightfold_location(x) for x in locations],
                raw.get("postedTs") or raw.get("t_create"), raw.get("id"),
                raw.get("department"),
            ))
        start += len(rows)
        if not rows or start >= int(data.get("count") or 0):
            break
        time.sleep(0.5)  # Microsoft answers bursts with 429
    return jobs


def _phenom(token: str, company: str, region: str, keyword: str = "intern") -> list[Job]:
    """Phenom People career sites. Token: `host|/locale/path`."""
    host, path = token.split("|", 1)
    page = _request(f"https://{host}{path}/search-results?keywords=intern")
    ref = re.search(r'"refNum"\s*:\s*"([^"]+)"', page)
    locale = re.search(r'"locale"\s*:\s*"([^"]+)"', page)
    if not ref:
        raise ValueError(f"no Phenom refNum on {host}")
    jobs: list[Job] = []
    start = 0
    while start < MAX_ROWS:
        body = {
            "lang": locale.group(1) if locale else "en_us", "deviceType": "desktop",
            "country": "us", "pageName": "search-results", "ddoKey": "refineSearch",
            "sortBy": "Most recent", "subsearch": "", "from": start, "jobs": True,
            "counts": False, "all_fields": [], "size": 50, "clearAll": False,
            "jdsource": "facets", "isSliderEnable": False, "pageId": "page20",
            "siteType": "external", "keywords": keyword, "global": True,
            "selected_fields": {}, "locationData": {}, "refNum": ref.group(1),
        }
        data = (_json(f"https://{host}/widgets", body).get("refineSearch") or {})
        rows = (data.get("data") or {}).get("jobs") or []
        for raw in rows:
            locations = raw.get("multi_location") or [raw.get("location") or ""]
            jobs.append(_job(
                "phenom", token, company, raw.get("title"),
                f"https://{host}{path}/job/{raw.get('jobId')}",
                locations, _iso(raw.get("postedDate")), raw.get("jobId") or raw.get("reqId"),
                raw.get("category"),
            ))
        start += len(rows)
        if not rows or start >= int(data.get("totalHits") or 0):
            break
    return jobs


def _jibe(token: str, company: str, region: str, keyword: str = "intern") -> list[Job]:
    """iCIMS Jibe front ends (`/api/jobs`). Token: the career-site host."""
    jobs: list[Job] = []
    page = 1
    while len(jobs) < MAX_ROWS:
        query = urllib.parse.urlencode({"keywords": keyword, "page": page, "limit": 100})
        data = _json(f"https://{token}/api/jobs?{query}")
        rows = data.get("jobs") or []
        for raw in rows:
            raw = raw.get("data", raw)
            location = ", ".join(x for x in (raw.get("city"), raw.get("state"),
                                             raw.get("country")) if x)
            jobs.append(_job(
                "jibe", token, company, raw.get("title"),
                raw.get("apply_url") if not raw.get("slug") else f"https://{token}/jobs/{raw['slug']}",
                [location], _iso(raw.get("posted_date") or raw.get("create_date")),
                raw.get("req_id") or raw.get("slug"),
            ))
        if not rows or len(jobs) >= int(data.get("totalCount") or 0):
            break
        page += 1
    return jobs


def _amazon(token: str, company: str, region: str, keyword: str = "intern") -> list[Job]:
    """amazon.jobs search. Token: unused (`amazon`)."""
    jobs: list[Job] = []
    offset = 0
    while offset < MAX_ROWS:
        query = urllib.parse.urlencode({"base_query": keyword, "country": "USA", "offset": offset,
                                        "result_limit": 100, "sort": "recent"})
        data = _json(f"https://www.amazon.jobs/en/search.json?{query}")
        rows = data.get("jobs") or []
        for raw in rows:
            jobs.append(_job(
                "amazon", token, company, raw.get("title"),
                f"https://www.amazon.jobs{raw.get('job_path')}",
                [raw.get("normalized_location") or raw.get("location") or ""],
                _amazon_date(raw.get("posted_date")), raw.get("id_icims") or raw.get("id"),
                raw.get("job_category"),
            ))
        offset += len(rows)
        if not rows or offset >= int(data.get("hits") or 0):
            break
    return jobs


def _amazon_date(value) -> int | None:
    try:
        return int(datetime.strptime(value, "%B %d, %Y").replace(tzinfo=timezone.utc).timestamp())
    except (TypeError, ValueError):
        return None


def _bofa(token: str, company: str, region: str) -> list[Job]:
    """careers.bankofamerica.com. Student programs sit on their own servlet, and
    keyword filters are ignored, so read both lists whole (`start` is a page index)."""
    jobs: list[Job] = []
    for servlet in ("campusjobssearchservlet", "jobssearchservlet"):
        data = _json(f"https://careers.bankofamerica.com/services/{servlet}?"
                     "search=getAllJobs&start=0&rows=5000")
        for raw in data.get("jobsList") or []:
            locations = (raw.get("additionalLocationsList") or raw.get("location") or "").split("; ")
            jobs.append(_job(
                "bofa", token, company, raw.get("postingTitle"),
                f"https://careers.bankofamerica.com{raw.get('jcrURL')}",
                locations, _iso(raw.get("postedDate")), raw.get("jobRequisitionId"),
                raw.get("family"),
            ))
    return jobs


GOLDMAN_QUERY = """query GetRoles($searchQueryInput: RoleSearchQueryInput!) {
  roleSearch(searchQueryInput: $searchQueryInput) {
    totalCount
    items { roleId jobTitle jobFunction locations { primary city state country } }
  }
}"""


def _goldman(token: str, company: str, region: str) -> list[Job]:
    """higher.gs.com campus programs (Summer Analyst etc.). No posting dates."""
    jobs: list[Job] = []
    page = 0
    while len(jobs) < MAX_ROWS:
        variables = {"searchQueryInput": {
            "page": {"pageSize": 100, "pageNumber": page}, "filters": [],
            "experiences": ["CAMPUS"], "searchTerm": "",
        }}
        data = _json("https://api-higher.gs.com/gateway/api/v1/graphql",
                     {"operationName": "GetRoles", "query": GOLDMAN_QUERY, "variables": variables})
        search = (data.get("data") or {}).get("roleSearch") or {}
        rows = search.get("items") or []
        for raw in rows:
            locations = [", ".join(x for x in (loc.get("city"), loc.get("state"), loc.get("country")) if x)
                         for loc in raw.get("locations") or []]
            # "2027 | Americas | New York | Engineering | Summer Analyst": the division
            # is the only role signal, and Goldman's "Engineering" is software.
            parts = [x.strip() for x in (raw.get("jobTitle") or "").split("|")]
            division = parts[3].lower() if len(parts) >= 5 else raw.get("jobFunction")
            jobs.append(_job(
                "goldman", token, company, raw.get("jobTitle"),
                f"https://higher.gs.com/roles/{raw.get('roleId')}", locations, None,
                raw.get("roleId"), division,
            ))
        page += 1
        if not rows or len(jobs) >= int(search.get("totalCount") or 0):
            break
    return jobs


def _google(token: str, company: str, region: str, keyword: str = "intern") -> list[Job]:
    """Google careers. Results are embedded in the page as the `ds:1` data blob."""
    jobs: list[Job] = []
    level = "INTERN_AND_APPRENTICE" if keyword in ("intern", "co-op") else "EARLY"
    for page in range(1, 11):
        query = urllib.parse.urlencode({"q": keyword, "location": "United States",
                                        "target_level": level, "page": page})
        html_text = _request(f"https://www.google.com/about/careers/applications/jobs/results?{query}")
        match = re.search(r"AF_initDataCallback\(\{key: 'ds:1', hash: '\d+', data:(.*?), sideChannel: \{\}\}\);",
                          html_text, re.S)
        if not match:
            raise ValueError("Google careers page carried no ds:1 results")
        data = json.loads(match.group(1))
        rows = data[0] or []
        for raw in rows:
            locations = [loc[0] for loc in raw[9] or [] if loc]
            created = raw[12][0] if raw[12] else None
            jobs.append(_job(
                "google", token, company, raw[1],
                f"https://www.google.com/about/careers/applications/jobs/results/{raw[0]}",
                locations, created, raw[0],
            ))
        total = data[2] or 0
        if not rows or len(jobs) >= total:
            break
    return jobs


def _apple(token: str, company: str, region: str) -> list[Job]:
    """jobs.apple.com Students team, US. Results ride in the router hydration data."""
    jobs: list[Job] = []
    for page in range(1, 11):
        html_text = _request("https://jobs.apple.com/en-us/search?location=united-states-USA"
                             f"&team=internships-STDNT-INTRN&page={page}")
        match = re.search(r"window\.__staticRouterHydrationData\s*=\s*JSON\.parse\((\".*?\")\);",
                          html_text, re.S)
        if not match:
            raise ValueError("Apple jobs page carried no hydration data")
        search = json.loads(json.loads(match.group(1)))["loaderData"]["search"]
        rows = search.get("searchResults") or []
        for raw in rows:
            locations = [", ".join(x for x in (loc.get("city"), loc.get("stateProvince"),
                                               loc.get("countryName")) if x)
                         for loc in raw.get("locations") or []]
            jobs.append(_job(
                "apple", token, company, raw.get("postingTitle"),
                f"https://jobs.apple.com/en-us/details/{raw.get('positionId')}/"
                f"{raw.get('transformedPostingTitle')}",
                locations, _iso(raw.get("postDateInGMT")), raw.get("id"),
            ))
        if not rows or len(jobs) >= int(search.get("totalRecords") or 0):
            break
    return jobs


META_CACHE = DB_PATH.parent / "meta_titles.json"


def _early(title: str) -> bool:
    # EARLY_CAREER titles too once new grad is switched back on (see filters.TARGET_CYCLES).
    return bool(INTERN_WORDS.search(title))


def _meta(token: str, company: str, region: str) -> list[Job]:
    """metacareers.com. The search API needs a session, so read the jobs sitemap
    and each job page's title once (cached); only internships get a full read."""
    sitemap = _request("https://www.metacareers.com/jobsearch/sitemap.xml", page=True)
    ids = list(dict.fromkeys(re.findall(r"/profile/job_details/(\d+)/", sitemap)))
    try:
        cache = json.loads(META_CACHE.read_text())
    except (OSError, ValueError):
        cache = {}

    def url(job_id: str) -> str:
        return f"https://www.metacareers.com/profile/job_details/{job_id}/"

    def title_of(job_id: str) -> tuple[str, str]:
        head = _request(url(job_id), page=True, limit=4096)
        found = re.search(r'og:title" content="([^"]+)"', head)
        return job_id, html_unescape(found.group(1)) if found else ""

    def locations_of(job_id: str) -> tuple[str, list[str]]:
        found = re.search(r'"title":"[^"]*","locations":(\[[^\]]*\])',
                          _request(url(job_id), page=True))
        return job_id, json.loads(found.group(1)) if found else []

    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            for job_id, title in pool.map(title_of, [i for i in ids if i not in cache]):
                cache[job_id] = {"title": title}
            wanted = [i for i in ids if _early(cache[i]["title"]) and "locations" not in cache[i]]
            for job_id, locations in pool.map(locations_of, wanted):
                cache[job_id]["locations"] = locations
    finally:
        live = set(ids)
        try:  # a fresh clone (e.g. a cloud agent) may not have data/; the cache is optional
            META_CACHE.parent.mkdir(parents=True, exist_ok=True)
            META_CACHE.write_text(json.dumps({k: v for k, v in cache.items() if k in live}))
        except OSError:
            pass
    return [
        _job("meta", token, company, cache[i]["title"], url(i), cache[i]["locations"], None, i)
        for i in ids if _early(cache[i]["title"])
    ]


def _morganstanley(token: str, company: str, region: str) -> list[Job]:
    """morganstanley.com Students & Graduates feed. Links go to its tal.net
    application site; the feed carries deadlines, not posting dates."""
    data = _json("https://www.morganstanley.com/web/career_services/webapp/service/"
                 "careerservice/resultset.json?opportunity=sg")
    jobs = []
    for raw in data.get("resultSet") or []:
        location = ", ".join(x for x in (raw.get("city"), raw.get("allState"), raw.get("country")) if x)
        jobs.append(_job(
            "morganstanley", token, company,
            html_unescape(html_unescape(raw.get("jobTitle") or "").replace("amp;", "&")),
            raw.get("url") or "", [location or raw.get("location") or ""], None,
            raw.get("jobNumber"),
        ))
    return jobs


def _deshaw(token: str, company: str, region: str) -> list[Job]:
    """deshaw.com. The Next.js page embeds every internship and regular job."""
    page = _request("https://www.deshaw.com/careers/choose-your-path", page=True)
    found = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', page, re.S)
    if not found:
        raise ValueError("D. E. Shaw careers page carried no __NEXT_DATA__")
    props = json.loads(found.group(1))["props"]["pageProps"]
    jobs = []
    for item in (props.get("internships") or []) + (props.get("regularJobs") or []):
        raw = item.get("data") or item
        offices = [x.get("name") or "" for x in raw.get("office") or item.get("office") or []]
        title = raw.get("displayName") or ""
        if not offices:  # "Software Developer Intern (New York) - Summer 2027"
            offices = re.findall(r"\(([^)]+)\)", title)[:1]
        jobs.append(_job(
            "deshaw", token, company, title,
            f"https://www.deshaw.com/careers/{raw.get('jobUrl')}", offices, None, raw.get("id"),
            ((raw.get("department") or {}).get("name")),
        ))
    return jobs


def _avature(token: str, company: str, region: str) -> list[Job]:
    """Avature career sites (Bloomberg, Two Sigma). Token: `host|listing path`.
    Server-rendered `<article>` cards; the page size is fixed by the site."""
    host, path = token.split("|", 1)
    jobs: list[Job] = []
    seen: set[str] = set()
    offset = 0
    while offset < MAX_ROWS:
        page = _request(f"https://{host}{path}?jobOffset={offset}", page=True)
        cards = page.split("<article")[1:]
        fresh = 0
        for card in cards:
            link = re.search(r'href="(https://[^"]+/JobDetail/[^"]*?/(\d+))"[^>]*>\s*([^<]+?)\s*</a>', card)
            if not link or link.group(2) in seen:
                continue
            seen.add(link.group(2))
            fresh += 1
            # Bloomberg tags the location; Two Sigma puts it in the first plain span.
            place = re.search(r'(?:list-item-location|paragraph_inner-span)">\s*([^<]+?)\s*<', card)
            location = html_unescape(place.group(1)) if place else ""
            # Two Sigma writes "United States - NY New York".
            us = re.fullmatch(r"United States\s*-\s*([A-Z]{2})\s+(.+)", location)
            if us:
                location = f"{us.group(2)}, {us.group(1)}"
            jobs.append(_job("avature", token, company, html_unescape(link.group(3)), link.group(1),
                             [location], None, link.group(2)))
        if not fresh:
            break
        offset += len(cards)
    return jobs


def _radancy(token: str, company: str, region: str, keyword: str = "intern") -> list[Job]:
    """Radancy/TalentBrew career sites (jobs.<company>.com). Token: the host. Pages until the total."""
    jobs: list[Job] = []
    seen: set[str] = set()
    page = 1
    while len(jobs) < MAX_ROWS:
        query = urllib.parse.urlencode({
            "ActiveFacetID": 0, "CurrentPage": page, "RecordsPerPage": 100, "Keywords": keyword,
            "Location": "", "IsPagination": "True" if page > 1 else "False",
            "SearchResultsModuleName": "Search Results", "SearchFiltersModuleName": "Search Filters",
            "SortCriterion": 0, "SortDirection": 0, "SearchType": 5,
        })
        markup = json.loads(_request(f"https://{token}/search-jobs/results?{query}")).get("results", "")
        links = list(re.finditer(r'<a[^>]+href="(/[^"]*job/[^"]+)"[^>]*data-job-id="(\d+)"[^>]*>(.*?)</a>',
                                 markup, re.S))
        fresh = 0
        for i, link in enumerate(links):
            path, req_id, inner = link.groups()
            # Location may sit inside the link (Intuit) or after it (Citi): search up to the next card.
            card = markup[link.start(): links[i + 1].start() if i + 1 < len(links) else len(markup)]
            if req_id in seen:
                continue
            seen.add(req_id)
            fresh += 1
            title = re.search(r"<h2[^>]*>(.*?)</h2>", inner, re.S)
            title = re.sub(r"<[^>]+>", "", title.group(1) if title else inner).strip()
            place = re.search(r'class="[^"]*location[^"]*"[^>]*>(.*?)<', card, re.S)
            location = html_unescape(place.group(1).strip()) if place else ""
            if not location or location.lower().startswith("multiple"):
                # The URL names the first site: /job/mountain-view/<title>/...
                slug = re.match(r"/(?:[a-z]{2}(?:-[a-z]{2})?/)?job/([^/]+)/", path)
                if slug and not slug.group(1).isdigit():
                    location = f"{slug.group(1).replace('-', ' ').title()}, United States"
            jobs.append(_job("radancy", token, company, html_unescape(title), f"https://{token}{path}",
                             [location], None, req_id))
        total = re.search(r'data-total-results="(\d+)"', markup) or re.search(r'data-total-job-results="(\d+)"', markup)
        if not fresh or (total and len(seen) >= int(total.group(1))):
            break
        page += 1
    return jobs


def _citi(token: str, company: str, region: str, keyword: str = "intern") -> list[Job]:
    """jobs.citi.com (Radancy). The results endpoint returns every match in one call."""
    query = urllib.parse.urlencode({
        "ActiveFacetID": 0, "CurrentPage": 1, "RecordsPerPage": 500, "Keywords": keyword,
        "Location": "", "IsPagination": "False", "SearchResultsModuleName": "Search Results",
        "SearchFiltersModuleName": "Search Filters", "SortCriterion": 0, "SortDirection": 0,
        "SearchType": 5,
    })
    page = json.loads(_request(f"https://jobs.citi.com/search-jobs/results?{query}")).get("results", "")
    cards = re.findall(
        r'class="sr-job-item__link" href="([^"]+)"[^>]*data-job-id="(\d+)"[^>]*>\s*([^<]+?)\s*</a>'
        r'.*?sr-job-location">([^<]*)<', page, re.S)
    return [
        _job("citi", token, company, html_unescape(title), f"https://jobs.citi.com{path}",
             [html_unescape(location)], None, req_id)
        for path, req_id, title, location in cards
    ]


IBM_FIELDS = ["keywords^1", "body^1", "url^2", "description^2", "h1s_content^2", "title^3", "field_text_01"]


def _ibm(token: str, company: str, region: str, keyword: str = "intern") -> list[Job]:
    """ibm.com/careers: IBM's own site search (appId careers, scope careers2), no ATS behind it."""
    jobs: list[Job] = []
    start = 0
    while start < MAX_ROWS:
        data = _json("https://www-api.ibm.com/search/api/v2", {
            "appId": "careers", "scopes": ["careers2"], "lang": "zz", "size": 100, "from": start,
            "query": {"bool": {"must": [{"simple_query_string": {"query": keyword, "fields": IBM_FIELDS}}]}},
            "sort": [{"dcdate": "desc"}],
            "_source": ["title", "url", "dcdate", "field_keyword_05", "field_keyword_08",
                        "field_keyword_18", "field_keyword_19"],
        })
        hits = (data.get("hits") or {}).get("hits") or []
        for hit in hits:
            raw = hit.get("_source") or {}
            url = raw.get("url") or ""
            if "JobDetail" not in url:
                continue
            # "Yorktown Heights, US" -> the city plus the full country name.
            city = re.sub(r",\s*US$", "", raw.get("field_keyword_19") or "")
            country = raw.get("field_keyword_05") or ""
            location = f"{city}, {country}" if city and country else city or country
            # Titles often name the site exactly ("Rochester, MN"); trust that over the bare city.
            named = re.findall(r"([A-Z][A-Za-z .]+?),\s*([A-Z]{2})\b", raw.get("title") or "")
            places = [f"{c.strip(' -')}, {s}" for c, s in named] or [location]
            job = _job("ibm", token, company, raw.get("title"), url, places,
                       _iso(raw.get("dcdate")), url.rsplit("=", 1)[-1], raw.get("field_keyword_08"))
            if (raw.get("field_keyword_18") or "").lower() == "internship":
                job.terms = ["Internship"]
            jobs.append(job)
        start += len(hits)
        total = ((data.get("hits") or {}).get("total") or {}).get("value") or 0
        if not hits or start >= total:
            break
    return jobs


def _successfactors(token: str, company: str, region: str, keyword: str = "intern") -> list[Job]:
    """SAP SuccessFactors career sites (server-rendered /search/). Token: host. Pages to the total."""
    jobs: list[Job] = []
    seen: set[str] = set()
    start = 0
    while start < MAX_ROWS:
        query = urllib.parse.urlencode({"q": keyword, "startrow": start})
        page = _request(f"https://{token}/search/?{query}", page=True)
        # Two layouts: table rows ("data-row") and tiles ("job-tile").
        rows = page.split('class="data-row')[1:] or page.split('<li class="job-tile ')[1:]
        if not rows and start == 0 and 'name="q"' not in page and "keywordsearch" not in page.lower():
            raise ValueError(f"no SuccessFactors results table on {token}")
        for row in rows:
            link = re.search(r'href="(/job/[^"]+)"[^>]*class="jobTitle-link[^"]*"[^>]*>\s*([^<]+?)\s*<', row) or \
                re.search(r'class="jobTitle-link[^"]*"[^>]*href="(/job/[^"]+)"[^>]*>\s*([^<]+?)\s*<', row)
            if not link:
                continue
            path = html_unescape(link.group(1))
            req_id = path.rstrip("/").rsplit("/", 1)[-1]
            if req_id in seen:
                continue
            seen.add(req_id)
            place = re.search(r'<span class="jobLocation">\s*([^<]+?)\s*</span>', row) or \
                re.search(r'-section-location-value">\s*([^<]+?)\s*<', row)
            # "Memphis, TN, US, 38109" -> "Memphis, TN"
            location = re.sub(r",\s*US(?:,\s*[\d-]+)?$", "", html_unescape(place.group(1))) if place else ""
            when = re.search(r'class="jobDate[^"]*">\s*([^<]+?)\s*<', row) or \
                re.search(r'-section-date-value">\s*([^<]+?)\s*<', row)
            posted = None
            if when:
                try:
                    posted = int(datetime.strptime(when.group(1).strip(), "%b %d, %Y")
                                 .replace(tzinfo=timezone.utc).timestamp())
                except ValueError:
                    pass
            jobs.append(_job("successfactors", token, company, html_unescape(link.group(2)),
                             f"https://{token}{path}", [location], posted, req_id))
        total = re.search(r"of <b>(\d+)</b>", page) or re.search(r"Showing \d+ to \d+ of (\d+) Jobs", page)
        start += len(rows)
        if not rows or not total or start >= int(total.group(1)):
            break
    return jobs


def _icims_location(text: str) -> str:
    """iCIMS writes "US-CO-Aurora" or "US-NJ-Newark | US-NY-New York"; return "Aurora, CO"."""
    first = text.split("|")[0].strip()
    parts = first.split("-", 2)
    if len(parts) == 3 and parts[0] in ("US", "USA") and len(parts[1]) == 2:
        return f"{parts[2].strip()}, {parts[1]}"
    return first


def _icims(token: str, company: str, region: str, keyword: str = "intern") -> list[Job]:
    """Classic iCIMS portals (careers-<company>.icims.com). Token: host. Pages to the last page."""
    jobs: list[Job] = []
    seen: set[str] = set()
    page = 0
    while len(jobs) < MAX_ROWS:
        query = urllib.parse.urlencode({"ss": 1, "searchKeyword": keyword, "in_iframe": 1, "pr": page})
        markup = _request(f"https://{token}/jobs/search?{query}", page=True)
        if page == 0 and "iCIMS" not in markup:
            raise ValueError(f"no iCIMS portal on {token}")
        cards = markup.split("iCIMS_JobCardItem")[1:]
        fresh = 0
        for card in cards:
            link = re.search(r'href="(https://[^"]+/jobs/(\d+)/[^"]*?/job)[^"]*"', card)
            if not link or link.group(2) in seen:
                continue
            seen.add(link.group(2))
            fresh += 1
            title = re.search(r"<h3[^>]*>\s*([^<]+?)\s*</h3>", card)
            place = re.search(r'field-label">Location</span>\s*</dt>\s*<dd[^>]*>\s*<span[^>]*>\s*([^<]+?)\s*<', card)
            kind = re.search(r'Position Type</dt>\s*<dd[^>]*>\s*<span[^>]*>\s*([^<]+?)\s*<', card)
            job = _job("icims", token, company, html_unescape(title.group(1)) if title else "",
                       link.group(1), [_icims_location(html_unescape(place.group(1)))] if place else [],
                       None, link.group(2))
            if kind and re.search(r"intern|co-?op", kind.group(1), re.I):
                job.terms = [kind.group(1)]
            jobs.append(job)
        last = re.search(r"Page \d+ of (\d+)", markup)
        page += 1
        if not fresh or not last or page >= int(last.group(1)):
            break
    return jobs


def html_unescape(text: str) -> str:
    import html
    return html.unescape(text)


# Keyword searches run once per recruiting lane; results merge by link.
LANE_KEYWORDS = ("intern", "co-op")


def _atlassian_place(text: str) -> str:
    """"Seattle - United States -   Seattle, Washington  United States" -> "Seattle, United States"."""
    parts = [x.strip() for x in text.split(" - ")]
    if len(parts) >= 2 and parts[0] and parts[1]:
        return parts[0] if parts[0] == parts[1] else f"{parts[0]}, {parts[1]}"
    return text.strip()


def _atlassian(token: str, company: str, region: str) -> list[Job]:
    """Atlassian's own listings feed: every opening in one JSON list. Token: unused."""
    rows = json.loads(_request("https://www.atlassian.com/endpoint/careers/listings"))
    jobs = []
    for row in rows:
        places = [_atlassian_place(x) for x in row.get("locations") or []]
        us = any("United States" in x for x in places)
        places = [x for x in places if x != "Remote" or us]
        url = row.get("applyUrl") or (row.get("portalJobPost") or {}).get("portalUrl") or ""
        jobs.append(_job("atlassian", token, company, row.get("title", ""), url, places, None,
                         row.get("id"), row.get("category")))
    return jobs


def _rippling(token: str, company: str, region: str) -> list[Job]:
    """Rippling ATS job boards (ats.rippling.com/<board>). Token: board slug. Pages to the end."""
    jobs, page = [], 0
    while page < 100:  # whole board, every page
        data = json.loads(_request(f"https://ats.rippling.com/api/v2/board/{token}/jobs?page={page}&pageSize=50"))
        for row in data.get("items") or []:
            places = []
            for loc in row.get("locations") or []:
                if loc.get("workplaceType") == "REMOTE" and loc.get("countryCode") == "US":
                    places.append("Remote, United States")
                elif loc.get("countryCode") == "US" and loc.get("city") and loc.get("stateCode"):
                    places.append(f"{loc['city']}, {loc['stateCode']}")
                else:
                    places.append(loc.get("name") or "")
            jobs.append(_job("rippling", token, company, row.get("name", ""), row.get("url", ""), places,
                             None, row.get("id"), (row.get("department") or {}).get("name")))
        page += 1
        if page >= int(data.get("totalPages") or 0):
            break
    return jobs


def _workable(token: str, company: str, region: str) -> list[Job]:
    """Workable accounts (apply.workable.com/<account>). Token: account slug. One call lists all."""
    data = json.loads(_request(f"https://apply.workable.com/api/v1/widget/accounts/{token}"))
    jobs = []
    for row in data.get("jobs") or []:
        places = []
        for loc in row.get("locations") or [row]:
            city, state, country = loc.get("city") or "", loc.get("region") or loc.get("state") or "", loc.get("country") or ""
            if country in ("United States", "US") and row.get("telecommuting") and not city:
                places.append("Remote, United States")
            else:
                places.append(", ".join(x for x in (city, state, country) if x))
        posted = None
        if row.get("published_on"):
            posted = int(datetime.strptime(row["published_on"], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
        job = _job("workable", token, company, row.get("title", ""), row.get("url", ""), places, posted,
                   row.get("shortcode"), row.get("department"))
        if re.search(r"intern", row.get("employment_type") or "", re.I):
            job.terms = ["Internship"]
        jobs.append(job)
    return jobs


def _lanes(search):
    def fetch(token: str, company: str, region: str) -> list[Job]:
        jobs: dict[str, Job] = {}
        for keyword in LANE_KEYWORDS:
            for job in search(token, company, region, keyword):
                jobs.setdefault(job.url, job)
        return list(jobs.values())
    fetch.__name__ = search.__name__
    return fetch


FETCHERS = {
    "oracle": _oracle, "eightfold": _lanes(_eightfold), "phenom": _lanes(_phenom),
    "jibe": _lanes(_jibe), "amazon": _lanes(_amazon), "bofa": _bofa, "goldman": _goldman,
    "google": _lanes(_google),
    "apple": _apple, "meta": _meta, "morganstanley": _morganstanley,
    "deshaw": _deshaw, "avature": _avature, "citi": _lanes(_citi),
    "radancy": _lanes(_radancy),
    "successfactors": _lanes(_successfactors),
    "icims": _lanes(_icims),
    "atlassian": _atlassian, "rippling": _rippling, "workable": _workable,
    "ibm": _lanes(_ibm),
}
