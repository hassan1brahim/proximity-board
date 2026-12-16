#!/usr/bin/env python3
"""Stateless job scan for agents that only have a clone of this repo (e.g. ChatGPT).

Runs the board's own scrapers and relevance rules, and prints the matches. Writes no
database, needs no venv, launchd or home-directory state: Python 3.9+ standard library
and outbound HTTPS are enough. On the user's Mac it reads `data/board.db` (read-only) only
to learn extra company boards; anywhere else it uses the committed `config/boards.json`.

    python scripts/scan.py                               # fast feeds, JSON on stdout
    python scripts/scan.py --since-hours 24 --format md  # what appeared in the last day
    python scripts/scan.py --sources all --exclude seen.txt

See docs/WEB_AGENT.md for the agent-facing contract.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from board.filters import CYCLE_LABEL, TARGET_CYCLES, UNSPECIFIED, BoardConfig, classify  # noqa: E402
from board.geo import TIER_LABELS  # noqa: E402
from board.scoring import score_job  # noqa: E402
from board.sources import REGISTRY  # noqa: E402
from board.store import link_id  # noqa: E402

# Quick (about 1-4 minutes together): curated lists plus Greenhouse/Lever/Ashby boards.
FAST = ["simplify", "vansh", "speedyapply", "ats", "yc"]
# Slow or rate-limited: company career sites (~5-10 min) and LinkedIn (~10-30 min).
SLOW = ["career_pages", "linkedin"]
KIND_LABEL = {"intern": "Intern", "coop": "Co-op", "fulltime": "New grad"}
CSV_FIELDS = ["score", "company", "title", "kind", "cycle", "location", "posted", "url", "sources", "key"]


def _iso(ts: int | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d") if ts else None


def _run(name: str, cfg: BoardConfig) -> tuple[str, object, float]:
    started = time.time()
    try:
        result = REGISTRY[name](cfg)
    except Exception as exc:  # noqa: BLE001 - one source must not sink the scan
        from board.sources import SourceResult
        result = SourceResult(name, False, [], 0, f"crash: {exc}")
    return name, result, time.time() - started


def scan(sources: list[str], cfg: BoardConfig, *, since_hours: float | None = None,
         exclude: set[str] | None = None, now: int | None = None) -> dict:
    now = int(time.time()) if now is None else now
    exclude = exclude or set()
    health, merged = [], {}
    with ThreadPoolExecutor(max_workers=min(4, len(sources)) or 1) as pool:
        for name, result, seconds in pool.map(lambda n: _run(n, cfg), sources):
            health.append({"source": name, "ok": result.ok, "fetched": result.fetched,
                           "kept": len(result.jobs), "seconds": round(seconds, 1),
                           "note": (result.note or "")[:200]})
            for job in result.jobs:
                ident = job.key
                if ident in merged:
                    merged[ident]["sources"].add(name)
                    continue
                merged[ident] = {"job": job, "sources": {name}}

    seen_links, jobs = set(), []
    cutoff = now - since_hours * 3600 if since_hours else None
    for ident, entry in merged.items():
        job = entry["job"]
        link = link_id(job.url)
        if link in seen_links or ident in exclude or job.url in exclude or link in exclude:
            continue
        if cutoff and job.date_posted and job.date_posted < cutoff:
            continue
        seen_links.add(link)
        kind, cycles = classify(job)
        score = score_job(job, now=now)
        jobs.append({
            "key": ident, "company": job.company, "title": job.title, "url": job.url,
            "kind": KIND_LABEL.get(kind or "", ""), "cycle": " / ".join(CYCLE_LABEL[c] for c in cycles),
            "location": job.place_label or ", ".join(job.locations), "tier": job.tier,
            "tier_label": TIER_LABELS.get(job.tier, ""), "posted": _iso(job.date_posted),
            "score": score.priority, "why": score.reasons[:4], "sources": sorted(entry["sources"]),
            "description": (job.description or "")[:600] or None,
        })
    jobs.sort(key=lambda j: (-j["score"], j["company"].lower()))
    return {"generated": datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="seconds"),
            "sources": sorted(health, key=lambda h: h["source"]), "count": len(jobs), "jobs": jobs}


def to_markdown(report: dict, limit: int) -> str:
    lines = [f"# Job scan {report['generated']}", "", f"{report['count']} matching roles.", "",
             "| Source | OK | Fetched | Kept | Seconds | Note |", "|---|---|---|---|---|---|"]
    for h in report["sources"]:
        lines.append(f"| {h['source']} | {'yes' if h['ok'] else 'NO'} | {h['fetched']} | {h['kept']} "
                     f"| {h['seconds']} | {h['note'].replace('|', '/')} |")
    lines += ["", "| Score | Company | Role | Type | Cycle | Location | Posted |", "|---|---|---|---|---|---|---|"]
    for j in report["jobs"][:limit]:
        title = j["title"].replace("|", "/")
        lines.append(f"| {j['score']} | {j['company'].replace('|', '/')} | [{title}]({j['url']}) | {j['kind']} "
                     f"| {j['cycle']} | {j['location'].replace('|', '/')} | {j['posted'] or 'n/a'} |")
    return "\n".join(lines) + "\n"


def to_csv(report: dict, limit: int) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_FIELDS, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for j in report["jobs"][:limit]:
        writer.writerow({**j, "sources": " ".join(j["sources"])})
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sources", nargs="*", default=FAST,
                        help=f"source names, or 'all' (= {' '.join(FAST + SLOW)}). Default: {' '.join(FAST)}")
    parser.add_argument("--since-hours", type=float,
                        help="drop roles whose known posting date is older; undated roles are kept")
    parser.add_argument("--max-tier", type=int, default=3,
                        help="0 NJ, 1 NY, 2 remote US, 3 rest of US, 4 international (default 3)")
    parser.add_argument("--cycles", nargs="*", choices=[*TARGET_CYCLES, UNSPECIFIED],
                        help="default: Summer 2027, Fall 2027 and unspecified")
    parser.add_argument("--exclude", type=Path,
                        help="file of keys or URLs already reported, one per line")
    parser.add_argument("--format", choices=["json", "md", "csv"], default="json")
    parser.add_argument("--limit", type=int, default=500, help="rows to print (md/csv); json prints all")
    parser.add_argument("--out", type=Path, help="write here instead of stdout")
    args = parser.parse_args(argv)

    sources = FAST + SLOW if args.sources == ["all"] else args.sources
    unknown = [s for s in sources if s not in REGISTRY]
    if unknown:
        parser.error(f"unknown sources: {', '.join(unknown)} (known: {', '.join(REGISTRY)})")
    cfg = BoardConfig(max_tier=args.max_tier, linkedin_mode="fast")
    if args.cycles:
        cfg.cycles = set(args.cycles)
    exclude = set()
    if args.exclude and args.exclude.exists():
        exclude = {line.strip() for line in args.exclude.read_text().splitlines() if line.strip()}

    report = scan(sources, cfg, since_hours=args.since_hours, exclude=exclude)
    if args.format == "json":
        text = json.dumps(report, indent=1)
    elif args.format == "md":
        text = to_markdown(report, args.limit)
    else:
        text = to_csv(report, args.limit)
    if args.out:
        args.out.write_text(text)
        print(f"{report['count']} roles -> {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
