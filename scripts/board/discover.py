"""Find Greenhouse, Lever and Ashby boards for companies the board knows only by name.

`ats.discover_boards` learns a board only from a posting URL that already points
at it, so a company seen only through Simplify's redirect links or LinkedIn is
never polled directly. This probes the public board APIs with slugs derived from
the company name and keeps a hit only when the board proves it is that company:
Greenhouse returns the board's name, and Lever/Ashby postings must mention it.
Every probe, hit or miss, is stored so a company is retried at most monthly.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher

from .store import _slug

UA = "codex-job-ops/1.0 (personal job monitor)"
RETRY_DAYS = 30
# Trailing words a board slug usually drops: "Palantir Technologies" is `palantir`.
GENERIC_TAIL = {"technologies", "technology", "tech", "labs", "lab", "systems", "software",
                "ai", "health", "bio", "therapeutics", "solutions", "services", "global", "us", "usa",
                "america", "financial", "capital", "partners", "hq", "io"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS ats_probes (
    company_norm TEXT PRIMARY KEY,
    company      TEXT NOT NULL,
    vendor       TEXT,
    token        TEXT,
    probed_at    INTEGER NOT NULL
);
"""


def _get(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def _core(words: list[str]) -> list[str]:
    core = list(words)
    while len(core) > 1 and core[-1] in GENERIC_TAIL:
        core.pop()
    return core


def slugs(company: str) -> list[str]:
    words = _slug(company).split()
    if not words:
        return []
    out = ["".join(words), "-".join(words)]
    core = _core(words)
    if core != words:
        out += ["".join(core), "-".join(core)]
    return list(dict.fromkeys(s for s in out if len(s) >= 3))


def _mentions(text: str, company: str) -> bool:
    """The postings name the company: every distinctive word of its core name appears."""
    words = [w for w in _core(_slug(company).split()) if len(w) >= 3]
    return bool(words) and all(w in text.lower() for w in words[:2])


def probe(company: str) -> tuple[str, str] | None:
    """Return (vendor, token) for the first board that verifiably belongs to `company`."""
    norm = _slug(company)
    for token in slugs(company):
        quoted = urllib.parse.quote(token)
        board = _get(f"https://boards-api.greenhouse.io/v1/boards/{quoted}")
        if board and SequenceMatcher(None, _slug(board.get("name") or ""), norm).ratio() >= 0.85:
            return "greenhouse", token
        postings = _get(f"https://api.lever.co/v0/postings/{quoted}?mode=json&limit=3")
        if postings and _mentions(json.dumps(postings), company):
            return "lever", token
        board = _get(f"https://api.ashbyhq.com/posting-api/job-board/{quoted}")
        if board and _mentions(json.dumps(board.get("jobs", [])[:3]), company):
            return "ashby", token
    return None


def candidates(conn: sqlite3.Connection, known_companies: set[str], now: int) -> list[str]:
    conn.executescript(SCHEMA)
    recent = {row[0] for row in conn.execute(
        "SELECT company_norm FROM ats_probes WHERE probed_at > ?", (now - RETRY_DAYS * 86400,))}
    names: dict[str, str] = {}
    for (company,) in conn.execute("SELECT company FROM jobs WHERE tier <= 3 ORDER BY first_seen DESC"):
        norm = _slug(company)
        if norm and norm not in known_companies and norm not in recent:
            names.setdefault(norm, company)
    return list(names.values())


def run(conn: sqlite3.Connection, known_companies: set[str], limit: int | None = None,
        workers: int = 8) -> list[tuple[str, str, str]]:
    now = int(time.time())
    todo = candidates(conn, known_companies, now)[:limit]

    def one(company: str):
        try:
            return company, probe(company), None
        except Exception as exc:  # noqa: BLE001 - a transient error is retried next run
            return company, None, exc

    found = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for company, hit, error in pool.map(one, todo):
            if error is not None:
                continue
            vendor, token = hit or (None, None)
            conn.execute(
                """INSERT INTO ats_probes(company_norm, company, vendor, token, probed_at)
                   VALUES (?,?,?,?,?) ON CONFLICT(company_norm) DO UPDATE SET
                   vendor=excluded.vendor, token=excluded.token, probed_at=excluded.probed_at""",
                (_slug(company), company, vendor, token, now),
            )
            if hit:
                found.append((company, vendor, token))
    conn.commit()
    return found


def found_boards(conn: sqlite3.Connection) -> dict[tuple[str, str, str], str]:
    """Boards discovered by probing, keyed like `ats.discover_boards`."""
    conn.executescript(SCHEMA)
    rows = conn.execute("SELECT company, vendor, token FROM ats_probes WHERE vendor IS NOT NULL")
    return {(vendor, "global", token): company for company, vendor, token in rows}
