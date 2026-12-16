# Sources

Each source is one module in `scripts/board/sources/`. Add a board by adding a module there.

| Source | State | How |
|---|---|---|
| **Simplify / Pitt CSC** | Working | `listings.json` from the GitHub repos. ~34k rows, ~4k live. Carries category, terms and sponsorship. This is the backbone. |
| **vanshb03** | Working | Same JSON shape, independent contributor pool. Adds roles Simplify misses. |
| **LinkedIn** | Working | Public guest endpoint, no login, 10 cards a page. `--linkedin-mode fast` (hourly): broad intern/internship/co-op searches over your configured geographies, last 24h, newest first. `deep` (daily): adds 15 role searches over the last week without LinkedIn's internship facet, because many internships are filed as Entry level; the title filter keeps only internships. A LinkedIn sighting never overwrites a row another feed owns, and LinkedIn rows expire after 7 days unseen rather than on one missed run. |
| **Direct ATS** | Working | Learns Greenhouse, Lever, Ashby, Workday, and SmartRecruiters board IDs from known U.S. job URLs, then polls the companies directly. All feeds run hourly. Full descriptions arrive inline for Greenhouse/Ashby/Lever. |
| **SpeedyApply** | Working | `speedyapply/2027-SWE-College-Jobs` README tables (no JSON, so parsed; a layout change reports BLOCKED). US SWE internships incl. off-cycle co-ops; ~830 rows, posting date from the Age column. |
| **Y Combinator** | Working | Parses the structured `data-page` payload on YC's public internships page. HTTP rejection, missing/schema-changed data, or a zero-row payload records the source as blocked. |
| **We Work Remotely** | Working | Public RSS for its four programming categories (~480 items), daily. Items are `Company: Title`; the board's normal filter keeps internships only (about 2 at a time). `USA Only` / worldwide regions are Remote (US), region-locked ones are international. A failed or empty fetch records the source as blocked. |
| **Indeed (JobSpy)** | Working, optional | `python-jobspy` in its own venv (`~/.codex-job-ops/jobspy-venv`, Python 3.10+), run as a subprocess so the board stays on the system Python. Six role searches over a few configured locations and the US, last 72h, daily. Uses the employer's direct link when Indeed has one, so it dedupes against ATS rows, and carries the full description. Treated as a search sample like LinkedIn. Glassdoor mirrors Indeed (`JOBSPY_SITES=indeed,glassdoor` to add it); Google Jobs and ZipRecruiter refuse unproxied requests. Records itself as blocked if the venv is missing. |
| **Fortune 500** | Partial | `config/fortune500.json` tracks every 2026 Fortune 500 company: watched, enrolled (added to `config/companies.json`), found but unverified, or blocked on a careers platform the board can't read yet (SuccessFactors, Paradox, iCIMS classic, Taleo, UKG). |
| **Probed ATS boards** | Working | `jobboard discover-boards` tries Greenhouse, Lever and Ashby slugs for companies the board knows only by name (about 1,000), keeping a board only when it verifiably names that company. Hits join the `ats` source; misses are retried after 30 days. The daily run probes 200 companies. |
| **Wellfound** | Working, daily | Its API, search and job pages sit behind a Cloudflare Turnstile challenge, but the public role pages (`/role/<slug>?page=N`, allowed by robots.txt) come from Cloudflare's cache with listings embedded as Next.js Apollo state. Sweeps every page of 7 engineering roles (~230 pages, ~3 min, 0.5 s apart): ~5,000 listings, ~130 internships. Pages rank by company, not date, and show at most 3 listings per company. `jobType: internship` counts as an internship even when the title doesn't say so. A challenged or schema-changed sweep records the source as blocked. |
| **Handshake** | On demand | No public feed and scraping is against its terms. When asked, Claude reads your own Handshake search in your logged-in Chrome and writes `data/handshake.json` (gitignored); the `handshake` source loads it; rows stay until the next import replaces them. Steps: `modes/handshake.md`. |
| **swelist** | Omitted | Its internship CLI reads an older Simplify repository; current Simplify cycles are already ingested directly. |

Blocked or structurally changed sources are recorded as blocked rather than silently returning
nothing, so `jobboard status` and the dashboard show real coverage. YC deliberately treats an HTTP
rejection, a missing/invalid embedded payload, or zero upstream rows as a source failure. A valid
page with rows that do not match the configured seasons or disciplines is reported as empty rather
than blocked.

## Health

Blocked or structurally changed sources are recorded as **blocked** rather than silently returning nothing, so `jobboard status` and the dashboard show real coverage. A board health ledger flags dead or blocked sources over time. YC deliberately treats an HTTP rejection, a missing or invalid embedded payload, or zero upstream rows as a source failure. A valid page whose rows do not match the configured seasons or disciplines is reported as empty, not blocked.

## See also

[Filtering](filtering.md) · [Using the board](../SKILL.md) · [Web agent guide](../../../../docs/WEB_AGENT.md)
