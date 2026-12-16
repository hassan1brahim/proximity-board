#!/usr/bin/env python3
"""Always-on board worker: each group of sources refreshes on its own clock, side by side.

Replaces the hourly batch, where a 3-minute Greenhouse pass waited behind ~25 min of
Workday and ~30 min of LinkedIn, so "hourly" was really every 1.5-2 hours.

Lanes (start-to-start; a lane that overruns starts again as soon as it finishes):
- fast      every 15 min: Greenhouse/Lever/Ashby, Simplify, vansh, speedyapply, YC, We Work Remotely
- career    every 60 min: Workday + company career sites, then the Fortune 500 boards
- linkedin  every 60 min: capped guest search, as before

After each lane: render the board and announce new jobs. Every hour: autoqueue the
strongest new roles. Workday and LinkedIn traffic is the same as the hourly run; only
the cheap public feeds are read more often.
"""

from __future__ import annotations

import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLI = [sys.executable, str(REPO / "scripts" / "jobboard.py")]


@dataclass
class Lane:
    name: str
    sources: list[str]
    every: int  # seconds, start to start
    delay: int = 0  # first start, so the lanes do not all begin at once
    extra: list[str] = field(default_factory=list)


LANES = [
    Lane("fast", ["ats", "simplify", "vansh", "speedyapply", "yc", "weworkremotely"], 15 * 60),
    Lane("career", ["career_pages", "f500"], 60 * 60, delay=60),
    Lane("linkedin", ["linkedin"], 60 * 60, delay=120, extra=["--linkedin-mode", "fast"]),
]
AUTOQUEUE_EVERY = 60 * 60


def wait_after(every: int, elapsed: float) -> float:
    """Seconds to sleep so runs start `every` apart; 0 when the run overran."""
    return max(0.0, every - elapsed)


def log(lane: str, text: str) -> None:
    stamp = time.strftime("%m-%d %H:%M:%S")
    for line in text.rstrip().splitlines() or [""]:
        print(f"{stamp} [{lane}] {line}", flush=True)


def run(lane: str, args: list[str], timeout: int = 3 * 3600) -> None:
    try:
        out = subprocess.run(CLI + args, cwd=REPO, capture_output=True, text=True, timeout=timeout)
        # Source summaries and errors only; per-job lines would flood the log.
        keep = [l for l in (out.stdout + out.stderr).splitlines()
                if l.startswith(("->", "   ", "!", "Board:", "Traceback")) or "new," in l or "Error" in l]
        log(lane, "\n".join(keep) or f"{args[0]} exit {out.returncode}")
    except subprocess.TimeoutExpired:
        log(lane, f"{args[0]} timed out after {timeout // 60} min")


class Worker:
    def __init__(self, lanes=LANES, runner=run, clock=time.monotonic):
        self.lanes, self.runner, self.clock = lanes, runner, clock
        self.stop = threading.Event()
        self.post_lock = threading.Lock()  # render/notify/autoqueue: one at a time
        self.last_autoqueue: float | None = None

    def after_lane(self, lane: Lane) -> None:
        with self.post_lock:
            if self.last_autoqueue is None or self.clock() - self.last_autoqueue >= AUTOQUEUE_EVERY:
                self.runner(lane.name, ["autoqueue", "--limit", "5", "--min-score", "78", "--tier", "3",
                                        "--max-age-hours", "2"])
                self.last_autoqueue = self.clock()
            self.runner(lane.name, ["render"])
            self.runner(lane.name, ["notify", "--tier", "3"])

    def lane_loop(self, lane: Lane) -> None:
        if self.stop.wait(lane.delay):
            return
        while not self.stop.is_set():
            started = self.clock()
            self.runner(lane.name, ["refresh", "--sources", *lane.sources, *lane.extra])
            self.after_lane(lane)
            if self.stop.wait(wait_after(lane.every, self.clock() - started)):
                return

    def start(self) -> list[threading.Thread]:
        threads = [threading.Thread(target=self.lane_loop, args=(lane,), name=lane.name, daemon=True)
                   for lane in self.lanes]
        for t in threads:
            t.start()
        return threads


def main() -> int:
    worker = Worker()
    signal.signal(signal.SIGTERM, lambda *_: worker.stop.set())
    log("worker", "started: " + "; ".join(f"{l.name} every {l.every // 60} min" for l in worker.lanes))
    threads = worker.start()
    try:
        while any(t.is_alive() for t in threads):
            time.sleep(5)
    except KeyboardInterrupt:
        worker.stop.set()
    log("worker", "stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
