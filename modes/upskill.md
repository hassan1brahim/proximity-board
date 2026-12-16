# Mode: Upskill

Use this when the user asks what to learn next, or after a run of rejections.

1. Gather evidence: the requirements sections of the last 30 days of high-priority JDs on the board
   (`search_jobs` with `max_tier: 3`, `days: 30`, then `get_job` for descriptions), the gaps recorded in
   `reports/`, and `python scripts/jobboard.py insights`.
2. Count how often each skill or tool is required versus merely preferred, and check each against `profile/master.md`.
3. Report the top five gaps by frequency, each with: how many postings ask for it, whether the user has partial
   evidence, and the smallest project that would close it (ideally an addition to an existing project such as
   a personal project or Job Ops, so it becomes a real resume line).

Only count a skill as a gap if `master.md` has no evidence for it. Never suggest claiming a skill before it is built.
