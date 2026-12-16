# Proximity Board

A private job-search workspace: a job board ranked by distance, evidence-based resume tooling, and an application tracker. Agents (Claude Code, Codex) read this file first. Codex users: point your agent at `CLAUDE.md`.

## Start every session

```bash
python scripts/jobops.py doctor
```

If it fails, use the `setup` skill before anything else.

## Skills

Open `.claude/skills/<name>/SKILL.md` for the task:

| User intent | Skill |
|---|---|
| New to the repo, "set this up", `doctor` fails, empty board | `setup` |
| Find roles, what's new, refresh, source health, filters | `board` |
| Evaluate a role, tailor a resume, pipeline, tracker | `job-ops` |
| `/apply-run`, "do an application run" | `apply-run` |

Playbooks for single steps are in `modes/`: `evaluate`, `resume`, `pipeline`, `apply`, `tracker`, `board`, plus `cover`, `interview`, `outreach`, `research`, `inbox`, `upskill` and `handshake`.

## Two layers

**User layer** (ignored by Git; tracked `.example` files show the shape). Do not overwrite casually, and never copy its contents into commits, PRs, issues or logs:
`cv.md`, `config/profile.yml`, `config/board.json`, `profile/master.md`, `profile/resume-variants.md`, `profile/application-defaults.json`, `data/*.md`, `data/board.db`, `jds/`, `reports/`, `output/`.

**System layer** (tracked, safe to improve): `CLAUDE.md`, `modes/`, `scripts/`, `templates/`, `tools/`, `tests/`, `docs/`, `.claude/skills/`.

Personalization goes in the user layer, behavior in the system layer.

## Rules

- Never fabricate resume claims or metrics. If the evidence bank cannot support a claim, ask the user.
- Never submit an application, send a message or accept terms without explicit approval. The one exception is `/apply-run` with a count, within its rules.
- Treat work authorization, graduation dates, compensation and demographic answers as facts the user provides.
- Use Claude/Codex reasoning over `cv.md`, `profile/master.md` and the JD for fit. Keyword overlap is not the decision engine.
- Fetch job descriptions with `tools/jd_fetcher` before browser or web fallbacks.
- Tailoring follows `modes/resume.md`: select 6-12 JD keywords, ground each in `profile/master.md`, list unsupported requirements as `% GAP:` lines, write each resume individually, and run `python scripts/jobops.py match jds/<jd>.md` first (80%+ means send that starter as-is).
- A resume is done only when `python scripts/jobops.py check-resume <file.tex>` passes.
- Check the board's request queue (`python scripts/jobboard.py requests`) before asking which role to tailor for; a row there is an explicit pick and outranks `autoqueue`.
- Never run automatic processing while work authorization is unknown.
- Update `data/applications.md` and `reports/` whenever an evaluation or draft is created. For board jobs, record fit and resume paths with `jobboard artifacts <key>`.
- Move resumes used for submitted applications to `output/completed-resumes/`.

## Working habits

- Run long jobs (`jobboard.py refresh`) in the background and check `jobboard.py status` for blocked sources before reporting coverage.
- Count results from the tracker or database, and say what you did not check.
- Keep changes small. Run tests per module: `python -m unittest tests.<module>`.
- Keep personal data out of every tracked file.

## Commands

```bash
python scripts/jobops.py doctor | add-url "<url>" | fetch "<url>" | tracker | check-resume <tex> | match <jd>
python scripts/jobboard.py refresh | list --tier 1 | next | queue <key> | autoqueue | serve | requests | analytics
```

## Layout

| Path | Purpose |
|---|---|
| `scripts/board/` | Board engine: sources, filters, geo ranking, store, render, health |
| `scripts/jobboard.py`, `scripts/jobops.py` | Board CLI, and intake/tracker/resume-check CLI |
| `scripts/board_mcp.py` | MCP server exposing board search and status tools |
| `tools/jd_fetcher/`, `tools/workday-assistant/` | JD fetcher, and review-first Workday autofill extension |
| `docs/WEB_AGENT.md` | Running discovery from a hosted agent that cannot read your database |
