# Automation

Optional macOS jobs keep the board fresh, and an MCP server lets an agent use it. Nothing here submits an application.

## Install the scheduled jobs

```bash
bash scripts/install-jobboard-schedule.sh
```

The installer derives your repository path and macOS username, fills the `__REPO_PATH__` and `__LABEL_PREFIX__` placeholders in each `scripts/com.user.codex-job-ops.*.plist`, and loads them with `launchctl`. Review the scripts and limits before enabling it.

Baseline notifications once first, so the first run does not announce the whole board:

```bash
python scripts/jobboard.py notify --mark-seen
```

## What runs

| Job | Script | What it does |
|---|---|---|
| `board-server` | `jobboard.py serve` | Keeps the board at `http://localhost:8765` running, restarting after a crash or login |
| `jobboard` | `jobboard_daily.sh` | Daily: pull sources, fetch descriptions for the closest jobs, notify |
| `jobboard-hourly` | `jobboard_hourly.sh` | Hourly discovery, including a capped, throttled LinkedIn pass |
| `jobboard-worker` | `jobboard_worker.py` | Always-on lanes refreshing on their own clocks: fast feeds every 15 minutes, career sites hourly, LinkedIn hourly. Renders the board and announces new jobs after each lane |
| `jobboard-recheck` | `jobboard_recheck.sh` | Every 15 minutes, retries only boards that failed their last check, so a dead board is confirmed quickly |
| `resume-archive` | `resume_archive.py` | Checks hourly so archiving of used resumes does not depend on a single run |

The worker's own notes say it replaces the hourly batch, so check `launchctl` for what is loaded before you leave both enabled.

Scheduled jobs stop after discovery, ranking, queueing, rendering and notification. They never evaluate roles, generate resumes or apply.

## Check and remove

```bash
launchctl print gui/$(id -u)/com.$(id -un).codex-job-ops.jobboard | head -20
launchctl kickstart -k gui/$(id -u)/com.$(id -un).codex-job-ops.jobboard
launchctl bootout gui/$(id -u)/com.$(id -un).codex-job-ops.jobboard
```

macOS asks once for permission to send notifications. If you deny it, `osascript` fails silently from then on.

## MCP server

`scripts/board_mcp.py` is a standard-library MCP server that lets Claude or Codex query and update the board as tools: `search_jobs`, `get_job`, `set_status`, `request_resume` and `board_summary`. It only records what you already did; it never applies to anything.

Register it with Claude Code:

```bash
claude mcp add job-ops -- /usr/bin/python3 "$(pwd)/scripts/board_mcp.py"
```

## Hosted agents

For a browsing-only model that cannot run code or reach your machine, see the [Web agent guide](../../../../docs/WEB_AGENT.md).
