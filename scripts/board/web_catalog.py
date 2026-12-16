"""Public job URLs a browsing-only model (ChatGPT web) can open itself.

`config/web_sources.json` lists the community feeds and, for every company board the
Mac has learned or that is listed by hand, a GET URL for its job API (or its search
page when the vendor only answers POST). docs/WEB_AGENT.md explains how to use it and
spells out the board's relevance rules so the model applies the same criteria.
Regenerate with `python scripts/jobboard.py export-boards`.
"""

from __future__ import annotations

import json
import time
import urllib.parse
from pathlib import Path

from .sources.ats import committed_boards, learned_boards
from .sources.career_sites import load_companies
from .store import DB_PATH, ROOT

WEB_SOURCES_PATH = ROOT / "config" / "web_sources.json"
q = urllib.parse.quote

FEEDS = [
    {"name": "SpeedyApply 2027 SWE internships", "format": "markdown tables", "size": "~270 KB",
     "url": "https://raw.githubusercontent.com/speedyapply/2027-SWE-College-Jobs/main/README.md",
     "notes": "US SWE internships incl. off-cycle co-ops; Age column = days since posted."},
    {"name": "aprameyak 2027 tech jobs", "format": "markdown tables", "size": "~70 KB",
     "url": "https://raw.githubusercontent.com/aprameyak/2027-tech-jobs/main/README.md",
     "notes": "Has an 'Off-Cycle Internships & Co-ops' section and an Education column (drop MS/PhD). "
              "Rows starting with ↳ belong to the company above. Some rows are Canadian."},
    {"name": "zshah101 automated internships", "format": "CSV", "size": "~490 KB",
     "url": "https://raw.githubusercontent.com/zshah101/Automated-List-Of-Summer-2027-and-Fall-2026-Tech-Internships/main/data/internships.csv",
     "notes": "Updated several times a day; season/sponsorship columns. Its off-season rows are Fall 2026 (skip those)."},
    {"name": "vanshb03 Summer 2027 internships", "format": "markdown tables", "size": "~500 KB",
     "url": "https://raw.githubusercontent.com/vanshb03/Summer2027-Internships/dev/README.md",
     "notes": "Community list; many rows carry no season."},
    {"name": "Simplify Summer 2027 internships", "format": "markdown/HTML tables", "size": "~790 KB",
     "url": "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/README.md",
     "notes": "The backbone list. Structured JSON (13 MB, usually too big to open): "
              "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/.github/scripts/listings.json"},
    {"name": "Simplify off-season internships", "format": "markdown/HTML tables", "size": "~1.4 MB",
     "url": "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/README-Off-Season.md",
     "notes": "Fall/Winter/Spring roles; keep only Fall 2027."},
    {"name": "Y Combinator internships", "format": "HTML page", "size": "small",
     "url": "https://www.ycombinator.com/internships", "notes": "Startup internships."},
    {"name": "Amazon jobs search", "format": "JSON", "size": "~100 KB per 10",
     "url": "https://www.amazon.jobs/en/search.json?base_query=intern&country=USA&result_limit=100&sort=recent",
     "notes": "Page with &offset=100, 200, ...; also try base_query=co-op."},
    {"name": "Google careers (internships)", "format": "HTML page", "size": "medium",
     "url": "https://www.google.com/about/careers/applications/jobs/results?q=intern&location=United%20States&target_level=INTERN_AND_APPRENTICE",
     "notes": "Add &page=2.. for more."},
    {"name": "Apple students", "format": "HTML page", "size": "medium",
     "url": "https://jobs.apple.com/en-us/search?location=united-states-USA&team=internships-STDNT-INTRN",
     "notes": "Internship team filter, US."},
]


def board_urls(vendor: str, region: str, token: str) -> dict:
    """A GET `api` URL when the vendor has one, else a human search `page`."""
    if vendor == "greenhouse":
        return {"api": f"https://boards-api.greenhouse.io/v1/boards/{q(token)}/jobs",
                "page": f"https://job-boards.greenhouse.io/{q(token)}"}
    if vendor == "lever":
        host = "api.eu.lever.co" if region == "eu" else "api.lever.co"
        return {"api": f"https://{host}/v0/postings/{q(token)}?mode=json",
                "page": f"https://jobs.lever.co/{q(token)}"}
    if vendor == "ashby":
        return {"api": f"https://api.ashbyhq.com/posting-api/job-board/{q(token)}",
                "page": f"https://jobs.ashbyhq.com/{q(token)}"}
    if vendor == "smartrecruiters":
        return {"api": f"https://api.smartrecruiters.com/v1/companies/{q(token)}/postings?q=intern&limit=100",
                "page": f"https://jobs.smartrecruiters.com/{q(token)}"}
    if vendor == "workday" and token.count("|") == 2:
        host, _tenant, site = token.split("|")
        return {"page": f"https://{host}/{q(site)}?q=intern"}  # the CXS API is POST-only
    if vendor == "oracle" and "|" in token:
        host, site = token.split("|", 1)
        finder = f'findReqs;siteNumber={site},keyword="internship",limit=100,sortBy=POSTING_DATES_DESC'
        return {"api": f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
                       f"?onlyData=true&finder={q(finder, safe=';=,')}",
                "page": f"https://{host}/hcmUI/CandidateExperience/en/sites/{q(site)}/jobs?keyword=intern"}
    if vendor == "eightfold" and "|" in token:
        host, domain = token.split("|", 1)
        return {"api": f"https://{host}/api/pcsx/search?domain={q(domain)}&query=intern&location=&start=0&sort_by=timestamp",
                "page": f"https://{host}/careers?query=intern"}
    if vendor == "phenom" and "|" in token:
        host, path = token.split("|", 1)
        return {"page": f"https://{host}{path}/search-results?keywords=intern"}
    if vendor == "jibe":
        return {"api": f"https://{token}/api/jobs?keywords=intern&page=1&limit=100",
                "page": f"https://{token}/jobs?keywords=intern"}
    return {}


def build(db_path=DB_PATH) -> dict:
    boards = learned_boards(db_path)
    for key, company in committed_boards().items():
        boards.setdefault(key, company)
    for entry in load_companies():
        region = "global" if entry["vendor"] in {"greenhouse", "lever", "ashby"} else "us"
        boards.setdefault((entry["vendor"], region, entry["board"]), entry["company"])
    companies = []
    for (vendor, region, token), company in boards.items():
        urls = board_urls(vendor, region, token)
        if urls:
            companies.append({"company": company, "vendor": vendor, **urls})
    companies.sort(key=lambda c: (c["company"].lower(), c["vendor"]))
    return {
        "generated": time.strftime("%Y-%m-%d"),
        "read_first": "docs/WEB_AGENT.md (relevance rules + workflow)",
        "feeds": FEEDS,
        "company_boards": companies,
    }


def export(path: Path = WEB_SOURCES_PATH, db_path=DB_PATH) -> int:
    data = build(db_path)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    return len(data["company_boards"])
