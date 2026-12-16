"""Per-board health for every company board (ats, career_pages, f500), with alerts.

Each run records, per board, whether it answered and how many rows it returned, in
data/board_health.json. States:

- ok: answered.
- down: failed its last run (shown at once in reports/board-health.md).
- failing: failed 2 checks in a row. `jobboard.py recheck` (every 15 min) retries
  down boards, so a dead board is confirmed within ~15 min instead of 2 hours.
  Failing boards are left to their hourly lane, which notices when they return.
- quiet: had listings, then answered with 0 rows twice (how a changed page looks).
- throttled: Workday rate limit; not a scraper bug, never alerted.

Moving into failing or quiet, and back to ok from either, sends a macOS notification.
If most boards in a run fail with network errors, the Mac is offline: nothing is counted.
"""

from __future__ import annotations

import fcntl
import json
import socket
import time
import urllib.error
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .store import ROOT

HEALTH_PATH = ROOT / "data" / "board_health.json"
REPORT_PATH = ROOT / "reports" / "board-health.md"
FAIL_CHECKS = 2
QUIET_RUNS = 2
OUTAGE_SHARE = 0.5  # more than half the boards failing on network errors = local outage
OUTAGE_MIN = 10
NOTIFY = None  # tests set a no-op here


@dataclass
class Outcome:
    vendor: str
    board: str
    company: str
    region: str
    rows: int | None  # None = failed
    error: Exception | None = None


def key(vendor: str, board: str) -> str:
    return f"{vendor}:{board}"


def _network(exc: Exception | None) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return False
    return isinstance(exc, (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError))


def _throttled(exc: Exception | None) -> bool:
    from .sources.ats import Throttled

    return isinstance(exc, Throttled)


@contextmanager
def _locked(path: Path):
    """The hourly run and the 15-minute recheck can overlap: serialize ledger writes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            ledger = json.loads(path.read_text()) if path.exists() else {}
        except ValueError:
            ledger = {}
        yield ledger
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(ledger, indent=1, sort_keys=True))
        tmp.replace(path)


def is_outage(outcomes: list[Outcome]) -> bool:
    net = sum(1 for o in outcomes if o.rows is None and _network(o.error))
    return net >= OUTAGE_MIN and net > OUTAGE_SHARE * len(outcomes)


def _apply(state: dict, o: Outcome, source: str, now: int) -> str | None:
    """Update one board's state; return the alert event, if any."""
    from .sources.f500 import diagnose

    before = state.get("state", "ok")
    state.update(company=o.company, source=source, vendor=o.vendor, board=o.board,
                 region=o.region, checked_at=now)
    if o.rows is None and _throttled(o.error):
        state["state"] = "throttled" if before in ("ok", "throttled") else before
        return None
    if o.rows is None:
        state["fails"] = state.get("fails", 0) + 1
        state.setdefault("down_since", now)
        state["error"] = f"{type(o.error).__name__}: {o.error}"[:200]
        state["cause"] = diagnose(o.error) if o.error else "unknown"
        state["state"] = "failing" if state["fails"] >= FAIL_CHECKS else "down"
        return "failing" if state["state"] == "failing" and before != "failing" else None
    for gone in ("fails", "down_since", "error", "cause"):
        state.pop(gone, None)
    state["last_ok"] = now
    state["last_rows"] = o.rows
    if o.rows:
        state["had_rows"] = True
        state["empty_runs"] = 0
    else:
        state["empty_runs"] = state.get("empty_runs", 0) + 1
    quiet = state.get("had_rows") and state["empty_runs"] >= QUIET_RUNS
    state["state"] = "quiet" if quiet else "ok"
    if quiet and before != "quiet":
        return "quiet"
    if state["state"] == "ok" and before in ("failing", "quiet"):
        return "recovered"
    return None


def record(source: str, outcomes: list[Outcome], *, path: Path | None = None,
           report_path: Path | None = None, now: int | None = None, notify=None) -> dict:
    """Fold one run's outcomes into the ledger. Returns {event: [board keys]}."""
    path, report_path = path or HEALTH_PATH, report_path or REPORT_PATH
    now = now or int(time.time())
    events: dict[str, list[str]] = {}
    if is_outage(outcomes):
        events["outage"] = [key(o.vendor, o.board) for o in outcomes if o.rows is None]
        _alert(events, {}, notify)
        return events
    with _locked(path) as ledger:
        for o in outcomes:
            k = key(o.vendor, o.board)
            event = _apply(ledger.setdefault(k, {}), o, source, now)
            if event:
                events.setdefault(event, []).append(k)
        if report_path:
            write_report(ledger, report_path, now)
        snapshot = dict(ledger)
    _alert(events, snapshot, notify)
    return events


def _alert(events: dict, ledger: dict, notify=None) -> None:
    if not events:
        return
    notify = notify or NOTIFY
    if notify is None:
        from .notify import _osascript as notify
    names = lambda ks: ", ".join(ledger.get(k, {}).get("company") or k for k in ks[:4]) + (  # noqa: E731
        f" +{len(ks) - 4} more" if len(ks) > 4 else "")
    if "failing" in events:
        ks = events["failing"]
        cause = ledger.get(ks[0], {}).get("cause", "")
        notify("Job board: boards down", f"{len(ks)} not responding", f"{names(ks)}. {cause}"[:220])
    if "quiet" in events:
        ks = events["quiet"]
        notify("Job board: boards went quiet", f"{len(ks)} now return 0 jobs", names(ks))
    if "recovered" in events:
        ks = events["recovered"]
        notify("Job board: boards back", f"{len(ks)} answering again", names(ks))
    if "outage" in events:
        notify("Job board: offline?", f"{len(events['outage'])} boards unreachable",
               "Most boards failed on network errors; not counted as board failures.")


def down(path: Path | None = None) -> list[dict]:
    """Boards that failed once and await confirmation. Confirmed failing boards are
    retried by their hourly lane, which also reports when they come back."""
    path = path or HEALTH_PATH
    try:
        ledger = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    return [s for s in ledger.values() if s.get("state") == "down"]


def write_report(ledger: dict, path: Path, now: int | None = None) -> None:
    now = now or int(time.time())
    stamp = lambda t: time.strftime("%m-%d %H:%M", time.localtime(t)) if t else "?"  # noqa: E731
    by_state: dict[str, list[dict]] = {}
    for s in ledger.values():
        by_state.setdefault(s.get("state", "ok"), []).append(s)
    lines = [
        "# Board health",
        "",
        f"Updated {stamp(now)}. Every company board the job board reads (ats, career_pages, f500).",
        f"OK {len(by_state.get('ok', []))} · down {len(by_state.get('down', []))} · "
        f"failing {len(by_state.get('failing', []))} · quiet {len(by_state.get('quiet', []))} · "
        f"throttled {len(by_state.get('throttled', []))}",
        "",
    ]
    sections = [
        ("failing", f"Failing: {FAIL_CHECKS}+ checks in a row (fix these)"),
        ("down", "Down: failed the last check, rechecked within 15 min"),
        ("quiet", f"Went quiet: had listings, 0 for {QUIET_RUNS}+ runs (check the page still parses)"),
    ]
    for state, title in sections:
        rows = sorted(by_state.get(state, []), key=lambda s: (s.get("down_since") or 0, s.get("company", "")))
        lines += [f"## {title}", ""]
        if not rows:
            lines.append("None.")
        for s in rows:
            where = f"{s.get('source')} {s.get('vendor')}:{s.get('board')}"
            if state == "quiet":
                lines.append(f"- **{s.get('company')}** ({where}): {s.get('empty_runs')} empty runs, "
                             f"last answered {stamp(s.get('last_ok'))}")
            else:
                lines.append(f"- **{s.get('company')}** ({where}): down since {stamp(s.get('down_since'))}, "
                             f"{s.get('fails')} checks. {s.get('cause')}")
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines))


def _online(host: str = "1.1.1.1", port: int = 443) -> bool:
    try:
        socket.create_connection((host, port), timeout=5).close()
        return True
    except OSError:
        return False


def recheck(*, path: Path | None = None, report_path: Path | None = None, notify=None,
            online=_online) -> tuple[int, dict]:
    """Retry only the boards that are down. Returns (boards checked, events)."""
    from .sources.ats import FETCHERS

    targets = [s for s in down(path) if s.get("vendor") in FETCHERS]
    if not targets or not online():  # offline: a failure now would say nothing about the board
        return 0, {}
    by_source: dict[str, list[Outcome]] = {}
    for s in targets:
        vendor, board, company, region = s["vendor"], s["board"], s.get("company") or s["board"], s.get("region") or "us"
        try:
            o = Outcome(vendor, board, company, region, len(FETCHERS[vendor](board, company, region)))
        except Exception as exc:  # noqa: BLE001
            o = Outcome(vendor, board, company, region, None, exc)
        by_source.setdefault(s.get("source") or "recheck", []).append(o)
    events: dict = {}
    for source, group in by_source.items():
        for event, ks in record(source, group, path=path, report_path=report_path, notify=notify).items():
            events.setdefault(event, []).extend(ks)
    return len(targets), events
