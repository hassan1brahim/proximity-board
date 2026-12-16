#!/usr/bin/env python3
"""MCP server for the job board, so Claude/Codex can query and update it as tools.

Standard library only (the board runs on the system Python 3.9): newline-delimited
JSON-RPC 2.0 over stdio, implementing initialize, tools/list and tools/call.
Register with:  claude mcp add job-ops -- /usr/bin/python3 <repo>/scripts/board_mcp.py
It never applies to anything; set_status only records what the user already did.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from board import store  # noqa: E402

PROTOCOL = "2025-06-18"
DESC_LIMIT = 6000

TOOLS = [
    {
        "name": "search_jobs",
        "description": "Search the job board. Matches company, title and location text; "
                       "results are ordered by priority score.",
        "inputSchema": {"type": "object", "properties": {
            "query": {"type": "string", "description": "Words that must all appear in company, title or place."},
            "max_tier": {"type": "integer", "description": "0 NJ, 1 NY, 2 remote US, 3 rest of US, 4 international."},
            "status": {"type": "string", "description": "Workflow status, e.g. NEW, APPLIED, INTERVIEW."},
            "days": {"type": "integer", "description": "Only jobs discovered in the last N days."},
            "limit": {"type": "integer", "default": 20},
        }},
    },
    {
        "name": "get_job",
        "description": "Full record for one job, including the cached description and score reasons.",
        "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]},
    },
    {
        "name": "set_status",
        "description": "Record a workflow status the user reached (APPLIED, OA, INTERVIEW, OFFER, REJECTED, "
                       "WITHDRAWN, ...). Only call this for something that already happened.",
        "inputSchema": {"type": "object", "properties": {
            "key": {"type": "string"}, "status": {"type": "string"}}, "required": ["key", "status"]},
    },
    {
        "name": "request_resume",
        "description": "Flag a job for a tailored resume (same as the board's Tailor button).",
        "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]},
    },
    {
        "name": "board_summary",
        "description": "Board counts, source health, application funnel and outcome insights.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

SUMMARY_FIELDS = ("key", "company", "title", "place_label", "tier", "status", "priority_score",
                  "fit_score", "url", "first_seen", "date_posted", "active")


def _summary(row) -> dict:
    return {f: row[f] for f in SUMMARY_FIELDS}


def search_jobs(conn, args: dict) -> list[dict]:
    sql, params = "SELECT * FROM jobs WHERE 1=1", []
    if args.get("max_tier") is not None:
        sql += " AND tier <= ?"
        params.append(int(args["max_tier"]))
    if args.get("status"):
        sql += " AND status = ?"
        params.append(args["status"].upper())
    else:
        sql += " AND active = 1"
    if args.get("days"):
        sql += " AND first_seen >= strftime('%s','now') - ?"
        params.append(int(args["days"]) * 86400)
    for word in (args.get("query") or "").split():
        sql += " AND (company || ' ' || title || ' ' || COALESCE(place_label,'')) LIKE ?"
        params.append(f"%{word}%")
    sql += " ORDER BY priority_score DESC, first_seen DESC LIMIT ?"
    params.append(min(int(args.get("limit") or 20), 100))
    return [_summary(r) for r in conn.execute(sql, params)]


def get_job(conn, args: dict) -> dict:
    row = conn.execute("SELECT * FROM jobs WHERE key=?", (args["key"],)).fetchone()
    if not row:
        raise ValueError(f"no job with key {args['key']!r}")
    out = _summary(row)
    out.update(locations=row["locations"], sponsorship=row["sponsorship"], terms=row["terms"],
               score_reasons=json.loads(row["score_reasons"] or "[]"),
               description=(row["description"] or "")[:DESC_LIMIT],
               resume_pdf=row["resume_pdf_path"], fit_report=row["fit_report_path"],
               reopened=row["reopened"])
    return out


def set_status(conn, args: dict) -> dict:
    if not store.set_status(conn, args["key"], args["status"]):
        raise ValueError(f"no job with key {args['key']!r}")
    return {"key": args["key"], "status": args["status"].upper()}


def request_resume(conn, args: dict) -> dict:
    if not store.request_resume(conn, args["key"]):
        raise ValueError(f"no job with key {args['key']!r}")
    return {"key": args["key"], "requested": True}


def board_summary(conn, args: dict) -> dict:
    runs = [{"source": r["source"], "ok": bool(r["ok"]), "kept": r["kept"], "note": r["note"]}
            for r in store.latest_runs(conn)]
    return {"counts": store.stats(conn), "sources": runs, "funnel": store.analytics(conn),
            "insights": store.insights(conn)}


HANDLERS = {"search_jobs": search_jobs, "get_job": get_job, "set_status": set_status,
            "request_resume": request_resume, "board_summary": board_summary}


def handle(conn, message: dict) -> dict | None:
    method, msg_id = message.get("method"), message.get("id")
    if msg_id is None:
        return None  # notifications need no reply
    if method == "initialize":
        version = (message.get("params") or {}).get("protocolVersion") or PROTOCOL
        result = {"protocolVersion": version, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "job-ops", "version": "1.0"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        params = message.get("params") or {}
        handler = HANDLERS.get(params.get("name"))
        if handler is None:
            return {"jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": -32602, "message": f"unknown tool {params.get('name')!r}"}}
        try:
            data = handler(conn, params.get("arguments") or {})
            result = {"content": [{"type": "text", "text": json.dumps(data, default=str)}]}
        except (ValueError, KeyError) as exc:
            result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": msg_id,
                "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def main() -> int:
    conn = store.connect()
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            reply = handle(conn, message)
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
