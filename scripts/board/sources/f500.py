"""Fortune 500: one scraper entry per company, run hourly, with health tracking.

`config/fortune500.json` lists, per company, the board(s) that read its own careers
site (vendor = a reader in ats.FETCHERS, board = that site's address). Each reader
pages through every result for the intern and co-op searches.

Per company and run: up to 3 tries per board (waits 5 s, 20 s). A company fails a
run when none of its boards answered. After 2 failed runs in a row it is written
to reports/f500-failures.md with the error and a likely cause, so it can be fixed.
A company whose boards answered but returned nothing for 2 runs after having
listings is reported too ("went quiet"), since that is how a changed site looks.
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .. import health as board_health
from ..filters import keep_job
from ..store import ROOT, Job, link_id

REGISTRY_PATH = ROOT / "config" / "fortune500.json"
HEALTH_PATH = ROOT / "data" / "f500_health.json"
REPORT_PATH = ROOT / "reports" / "f500-failures.md"
TRY_WAITS = (5, 20, None)  # 3 tries
FAIL_RUNS = 2
WORKERS = 8


def load_registry(path: Path = REGISTRY_PATH) -> list[dict]:
    if not path.exists():
        return []
    return json.loads(path.read_text()).get("companies", [])


def owned_boards(path: Path = REGISTRY_PATH) -> set[tuple[str, str]]:
    """Boards this source runs; the generic ats/career_pages sweeps skip them."""
    return {(b["vendor"], b["board"]) for c in load_registry(path) for b in c.get("boards") or []}


def diagnose(exc: Exception) -> str:
    """Best guess at why a board failed, phrased as what to check."""
    from .ats import Throttled

    if isinstance(exc, Throttled):
        return "rate limited: Workday kept answering 429; the shared pacer skipped it this run"
    if isinstance(exc, urllib.error.HTTPError):
        code = exc.code
        if (exc.headers or {}).get("x-oracle-rats-data", "").endswith("outage"):
            return "vendor outage: Oracle says this site is down on its side; clears on its own"
        if code == 422:
            return "rejected (422): Workday no longer knows this site name; rediscover it"
        if code == 429:
            return "rate limited (429): slow down or spread this vendor's requests"
        if code in (401, 403):
            return f"blocked ({code}): bot protection or the API now needs a token/cookie"
        if code == 404:
            return "not found (404): the careers site or board ID moved; rediscover it"
        if code in (301, 302, 303, 307, 308):
            return f"redirected ({code}): the site moved; follow it and update the board"
        if code >= 500:
            return f"server error ({code}): the site was down; usually clears on its own"
        return f"HTTP {code}"
    if isinstance(exc, (json.JSONDecodeError, KeyError, ValueError, TypeError, AttributeError)):
        return f"layout/API changed: the response no longer parses ({type(exc).__name__}: {exc})"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "timed out: the site is slow or silently dropping automated requests"
    if isinstance(exc, urllib.error.URLError):
        reason = str(exc.reason)
        if "SSL" in reason or "CERTIFICATE" in reason.upper():
            return f"TLS error: the site's certificate/handshake rejects this client ({reason[:80]})"
        if "Name or service not known" in reason or "nodename" in reason:
            return "DNS failure: the careers host no longer exists"
        return f"network error: {reason[:100]}"
    return f"{type(exc).__name__}: {str(exc)[:120]}"


def _run_board(vendor: str, board: str, company: str, sleep=time.sleep):
    from .ats import FETCHERS, Throttled

    last = None
    for wait in TRY_WAITS:
        try:
            region = "global" if vendor in {"greenhouse", "lever", "ashby"} else "us"
            return FETCHERS[vendor](board, company, region), None
        except Throttled as exc:  # the pacer already waited; more tries only add load
            return None, exc
        except Exception as exc:  # noqa: BLE001 - one company must not stop the rest
            last = exc
            if wait is not None:
                sleep(wait)
    return None, last


def _load_health(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


THROTTLED = "rate limited: Workday kept answering 429"


def health_key(entry: dict) -> str:
    """Rank alone is not unique: Fortune ties share a rank (e.g. #160 Applied Materials and Hartford)."""
    return f"{entry['rank']} {entry['name']}"


def _update_health(health: dict, entry: dict, rows: int | None, errors: list[str], now: int) -> dict:
    key = health_key(entry)
    state = health.get(key, {})
    state["name"] = entry["name"]
    state["checked_at"] = now
    if rows is None and errors and all(e.split(": ", 1)[-1].startswith(THROTTLED) for e in errors):
        # Skipped, not broken: nothing to fix in the scraper, so it does not count toward Failing.
        state["throttled_runs"] = state.get("throttled_runs", 0) + 1
    elif rows is None:  # every board failed
        state["fail_runs"] = state.get("fail_runs", 0) + 1
        state["last_errors"] = errors
    else:
        state["fail_runs"] = 0
        state["throttled_runs"] = 0
        state["last_ok"] = now
        state.pop("last_errors", None)
        state["partial_errors"] = errors or None
        if rows:
            state["had_rows"] = True
            state["empty_runs"] = 0
        else:
            state["empty_runs"] = state.get("empty_runs", 0) + 1
        state["last_rows"] = rows
    health[key] = {k: v for k, v in state.items() if v is not None}
    return health[key]


def write_report(registry: list[dict], health: dict, path: Path = REPORT_PATH, now: int | None = None) -> int:
    now = now or int(time.time())
    failing, quiet, throttled = [], [], []
    for entry in registry:
        state = health.get(health_key(entry)) or {}
        if state.get("throttled_runs", 0) >= FAIL_RUNS:
            throttled.append(entry)
        if state.get("fail_runs", 0) >= FAIL_RUNS:
            failing.append((entry, state))
        elif state.get("had_rows") and state.get("empty_runs", 0) >= FAIL_RUNS:
            quiet.append((entry, state))
    uncovered = [e for e in registry if not e.get("boards")]
    lines = [
        "# Fortune 500 scraper health",
        "",
        f"Updated {time.strftime('%Y-%m-%d %H:%M', time.localtime(now))}. Written by the `f500` source every run.",
        f"Covered: {len(registry) - len(uncovered)}/{len(registry)} companies. "
        f"Failing {FAIL_RUNS}+ runs in a row: {len(failing)}. Went quiet: {len(quiet)}.",
        "",
        "## Failing (fix these)",
        "",
    ]
    if not failing:
        lines.append("None.")
    for entry, state in failing:
        boards = ", ".join(f"{b['vendor']}:{b['board']}" for b in entry.get("boards") or [])
        lines.append(f"- **#{entry['rank']} {entry['name']}**: {state['fail_runs']} runs failed ({boards})")
        for error in state.get("last_errors") or []:
            lines.append(f"  - {error}")
    lines += ["", "## Went quiet (had listings, now 0 for 2+ runs: check the site still parses)", ""]
    if not quiet:
        lines.append("None.")
    for entry, state in quiet:
        lines.append(f"- #{entry['rank']} {entry['name']}: {state.get('empty_runs')} empty runs")
    lines += ["", "## Skipped: Workday rate limit (not a scraper bug; retried every run)", "",
              ", ".join(f"#{e['rank']} {e['name']}" for e in throttled) or "None."]
    lines += ["", "## Not covered yet", "",
              ", ".join(f"#{e['rank']} {e['name']} ({e.get('status')})" for e in uncovered) or "None.", ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines))
    return len(failing)


def fetch(cfg, *, registry_path: Path = REGISTRY_PATH, health_path: Path = HEALTH_PATH,
          report_path: Path = REPORT_PATH, sleep=time.sleep):
    from . import SourceResult
    from .ats import WORKDAY_PACER

    WORKDAY_PACER.reset()
    registry = load_registry(registry_path)
    entries = [e for e in registry if e.get("boards")]
    if not entries:
        return SourceResult("f500", False, [], 0, "registry has no boards")
    now = int(time.time())

    def run_company(entry):
        rows: list[Job] = []
        errors: list[str] = []
        answered = False
        outcomes = []
        for board in entry["boards"]:
            jobs, exc = _run_board(board["vendor"], board["board"], entry["name"], sleep)
            region = "global" if board["vendor"] in {"greenhouse", "lever", "ashby"} else "us"
            outcomes.append(board_health.Outcome(board["vendor"], board["board"], entry["name"], region,
                                           None if exc else len(jobs or []), exc))
            if exc is None:
                answered = True
                rows.extend(jobs or [])
            else:
                errors.append(f"{board['vendor']}:{board['board']}: {diagnose(exc)}")
        return entry, (rows if answered else None), errors, outcomes

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(run_company, entries))

    health = _load_health(health_path)
    seen: dict[str, Job] = {}
    fetched = failed = 0
    successful: set[tuple[str, str]] = set()
    board_health.record("f500", [o for *_, outs in results for o in outs],
                        path=health_path.with_name("board_health.json"), report_path=report_path.with_name("board-health.md"))
    for entry, rows, errors, _ in results:
        _update_health(health, entry, None if rows is None else len(rows), errors, now)
        if rows is None:
            failed += 1
            continue
        bad = {e.split(": ", 1)[0] for e in errors}
        for board in entry["boards"]:
            if f"{board['vendor']}:{board['board']}" not in bad:
                successful.add((board["vendor"], board["board"]))
        fetched += len(rows)
        for job in rows:
            if job.company and job.title and job.url and keep_job(job, cfg):
                seen.setdefault(link_id(job.url), job)
    health_path.parent.mkdir(parents=True, exist_ok=True)
    health_path.write_text(json.dumps(health, indent=1, sort_keys=True))
    alerts = write_report(registry, health, report_path, now)

    note = f"{len(entries) - failed}/{len(entries)} companies answered; {len(registry) - len(entries)} not covered yet"
    if alerts:
        note += f"; {alerts} failing {FAIL_RUNS}+ runs, see reports/f500-failures.md"
    return SourceResult("f500", bool(seen) or failed < len(entries), list(seen.values()), fetched, note, successful)
