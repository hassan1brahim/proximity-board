"""Board source plugins.

Every source exposes `fetch(cfg) -> SourceResult`. A source that cannot be
scraped returns ok=False with a reason rather than an empty list, so the board
can show "blocked" instead of silently implying there are no jobs there.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..store import Job


@dataclass
class SourceResult:
    name: str
    ok: bool
    jobs: list[Job] = field(default_factory=list)
    fetched: int = 0
    note: str = ""
    successful_boards: set[tuple[str, str]] = field(default_factory=set)


from . import ats, jobspy_source, linkedin, simplify, speedyapply, vansh, blocked, f500, handshake, wellfound, weworkremotely, yc  # noqa: E402

REGISTRY = {
    "simplify": simplify.fetch,
    "vansh": vansh.fetch,
    "speedyapply": speedyapply.fetch,
    "simplify_newgrad": simplify.fetch_new_grad,
    "vansh_newgrad": vansh.fetch_new_grad,
    "linkedin": linkedin.fetch,
    "ats": ats.fetch,
    "career_pages": ats.fetch_career_pages,
    "f500": f500.fetch,
    "wellfound": wellfound.fetch,
    "yc": yc.fetch,
    "weworkremotely": weworkremotely.fetch,
    # On demand only: reads data/handshake.json written from the user's Chrome (modes/handshake.md).
    "handshake": handshake.fetch,
    # Optional: needs its own Python 3.10+ venv (see sources/jobspy_source.py). Run daily, not hourly.
    "jobspy": jobspy_source.fetch,
}

# simplify_newgrad / vansh_newgrad stay registered but off while new grad is paused.
DEFAULT_SOURCES = ["ats", "career_pages", "f500", "simplify", "vansh", "speedyapply", "linkedin", "yc", "weworkremotely", "wellfound"]

__all__ = ["SourceResult", "REGISTRY", "DEFAULT_SOURCES", "Job"]
