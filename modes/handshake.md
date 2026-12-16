# Mode: Handshake import (on demand)

Use when the user asks to pull Handshake jobs onto the board ("check Handshake", "import Handshake").

Handshake has no public feed and its terms forbid scraping. Never script it, never store his session
or cookies, never run this unattended. Claude reads only what the user's own logged-in Chrome shows,
only when he asks.

## Steps

1. Load the Chrome tools (one ToolSearch call) and open a **new tab** on
   `https://app.joinhandshake.com/stu/postings` (school SSO; if it asks to log in, stop and ask
   the user to log in).
2. Filter: Job type **Internship**, posted in the last 30 days, keywords one at a time:
   `software`, `engineer`, `data`, `machine learning`. Locations: leave open (the board ranks NJ/NY first).
3. Read the result cards (and each job's page only if the card lacks location or type). For each:
   `id` (from the job URL), `title`, `company`, `url` (the Handshake job URL), `locations` (list),
   `remote` (bool), `job_type` ("Internship"), `posted_at` (unix seconds, if shown).
   Prefer the employer's own apply link as `url` when the page shows one: it dedupes against the
   board's direct feeds.
4. Write `data/handshake.json` (gitignored):
   `{"imported_at": <unix>, "imported_on": "YYYY-MM-DD", "jobs": [...]}`. Replace the whole file;
   jobs missing from a new import retire from the board.
5. `python3 scripts/jobboard.py refresh --sources handshake`, then report new rows.

Pace it like a person: a few seconds between pages, no more than ~10 result pages per import.
