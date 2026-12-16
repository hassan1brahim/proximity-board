---
name: board
description: Find, rank and work roles on the job board; refresh sources, queue roles, track statuses, tune filters, and troubleshoot blocked sources. Use when the user asks what's new, to find internships or roles, to refresh or fix the board, or to change a role's status.
---

# Use the board

The board finds early-career SWE, AI and data roles, scores them 0 to 100 (location 35%, freshness 25%, role relevance 20%, evidence-backed skill overlap 10%, preferred company 5%, application friction 5%), and hands the best ones to the evaluation and resume workflow. It never submits an application.

## Read first

`python scripts/jobops.py doctor`, then `config/board.json` (the user's home point and states). If either is missing, use the `setup` skill.

## Find roles

```bash
python scripts/jobboard.py refresh              # pull every source (minutes; run in the background)
python scripts/jobboard.py list --tier 1        # secondary-state roles
python scripts/jobboard.py next                 # top unworked role, as a brief
python scripts/jobboard.py status               # source health; report blocked sources
```

Report counts, not walls of rows. Lead with the user's primary state, then secondary, then remote. Name any blocked source, since it means coverage is thin there.

## Work a role

```bash
python scripts/jobboard.py describe --limit 25  # fetch descriptions, closest first
python scripts/jobboard.py queue <key>          # send one to data/pipeline.md
python scripts/jobboard.py autoqueue            # queue the top five new roles
python scripts/jobboard.py set-status <key> APPLIED
python scripts/jobboard.py requests             # roles the user flagged with the Tailor button
```

Statuses: `NEW`, `EVALUATING`, `RESUME_GENERATING`, `READY_TO_APPLY`, `APPLIED`, `OA`, `INTERVIEW`, `OFFER`, `REJECTED`, `WITHDRAWN`. Only record `APPLIED` after the user says they submitted.

Check `requests` before asking which role to tailor for: a row there is an explicit pick and outranks `autoqueue`. For evaluation and resume steps, follow `modes/evaluate.md` and `modes/resume.md`.

## Rules

- Location tiers come from the user's config: 0 primary state, 1 secondary state, 2 remote US, 3 rest of US by distance, 4 international. A role in several places ranks by its best one.
- Ghost-job signals: **Reposted xN** and **Open 180d+** are reasons to check before spending time on a resume.
- After changing the geo config, run `python scripts/jobboard.py recompute` (no network), not `refresh`.
- Descriptions are never overwritten by a refresh, so refreshing is cheap and safe.
- Never run automatic processing while the user's work authorization is unknown.

## References

Read only the one you need:

- [sources.md](references/sources.md): every source, how it works, and its failure modes.
- [filtering.md](references/filtering.md): recruiting cycles and role guards, and where to tune them (`scripts/board/filters.py`).
- [automation.md](references/automation.md): scheduled jobs, the MCP server, hosted agents.
- [troubleshooting.md](references/troubleshooting.md): stale distances, LinkedIn 429s, missing notifications.
