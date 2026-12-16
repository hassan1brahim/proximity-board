# Proximity Board

A private-by-default job-search workspace for Codex or Claude Code. It finds early-career SWE, AI and data roles, ranks them by how close they are to you, then helps you tailor resumes and track every application. It never submits an application on its own.

- **Board:** a local site at `http://localhost:8765`, ranked by distance from your home point, fed by public job feeds, company career pages, Fortune 500 sites and curated lists.
- **Resumes:** evidence-grounded, one-page LaTeX resumes, validated before you use them.
- **Tracking:** a SQLite workflow tracker with statuses, reminders and analytics.
- **Agent tools:** playbooks in `modes/`, skills in `.claude/skills/`, and an MCP server so an agent can search the board.

## Quick start

Ask your agent: **"Set this up for me."** It follows the `setup` skill. To do it by hand:

```bash
cp config/board.example.json config/board.json   # then copy the other .example files (see the setup skill)
python scripts/jobops.py doctor
python scripts/jobboard.py refresh
python scripts/jobboard.py serve                 # open http://localhost:8765
```

You need Python 3 and Git. Resume validation also needs `tectonic`, `pdfinfo` and `pdftotext`.

## Skills

Everything an agent needs to run this repo lives in `.claude/skills/`. Codex reads the same routing from `AGENTS.md`.

| Skill | Use it to |
|---|---|
| `setup` | Create your private files, configure the board, and run it the first time |
| `board` | Find and rank roles, queue them, track status, tune filters, fix sources |
| `job-ops` | Evaluate a role, tailor a resume, process the pipeline, track applications |
| `apply-run` | Batch-apply through your own browser, with you approving anything that needs your words |

## Privacy

Git tracks code and blank examples only. Your profile, resumes, application history, job descriptions, reports and databases are ignored. Do not remove those ignore rules unless you intend to publish private career data.

## Learn more

- [`docs/architecture.md`](docs/architecture.md): layout and how the board engine fits together
- [`docs/WEB_AGENT.md`](docs/WEB_AGENT.md): running discovery from a hosted agent that cannot read your database
- [`docs/MAINTENANCE.md`](docs/MAINTENANCE.md): weekly review and data audit
- [`DATA_CONTRACT.md`](DATA_CONTRACT.md): which files are yours and which are the system's
