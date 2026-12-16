# Mode: Inbox Sync

Use this when the user asks to check his email for application updates ("any replies?", "sync my inbox").

## Steps

1. Search Gmail (connector) for the last 14 days, or since the last sync noted in `data/applications.md`:
   `(application OR applying OR interview OR assessment OR "next steps" OR unfortunately OR offer) newer_than:14d`.
   Also search the senders of known ATS mail: greenhouse, lever, ashbyhq, myworkday, smartrecruiters, hackerrank, codesignal.
2. Classify each message into one status: `APPLIED` (receipt), `OA` (assessment link), `INTERVIEW`
   (scheduling or invite), `OFFER`, `REJECTED`, or `NONE` (newsletters, job alerts, marketing).
3. Resolve the job: call the `job-ops` MCP `search_jobs` tool with the company name (or
   `python scripts/jobboard.py list --company "<name>"`). If several roles match, use the role named in the email; if
   still ambiguous, list the candidates instead of guessing.
4. Present one table: date, company, role, email subject, proposed status, job key, confidence.
5. Apply only the rows the user approves, with `set_status` (MCP) or
   `python scripts/jobboard.py set-status <key> <STATUS>`, and note the sync date in `data/applications.md`.

## Rules

- Read-only on Gmail: never reply, archive, label, or delete.
- Never downgrade a status (an `INTERVIEW` job does not go back to `APPLIED` because of a late receipt).
- An OA or interview deadline goes in the summary first, with the date.
