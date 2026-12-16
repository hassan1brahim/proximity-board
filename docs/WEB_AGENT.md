# Web agent guide (ChatGPT and other browsing-only models)

For a model that can read this repo (e.g. through the GitHub connector) and open public
URLs, but cannot run code or reach the user's Mac. Everything here is read-only: never apply,
email, or contact anyone.

## 1. Where the jobs are

`config/web_sources.json` lists every public source the Mac's job board scans:

- **`feeds`**: community lists and big-company search endpoints (Markdown, CSV, JSON, HTML).
  Small ones first: aprameyak (~70 KB, has an off-cycle co-op section), SpeedyApply,
  zshah101's CSV, vanshb03, then Simplify (large).
- **`company_boards`**: ~1,850 company boards. Each has an `api` (GET, JSON) and/or a `page`:

| Vendor | `api` returns | Notes |
|---|---|---|
| greenhouse | `{"jobs":[{title, absolute_url, location.name, first_published}]}` | add `?content=true` for descriptions (larger) |
| lever | list of `{text, hostedUrl, categories.location, createdAt}` | `createdAt` is ms since epoch |
| ashby | `{"jobs":[{title, jobUrl, location, publishedAt, employmentType}]}` | `employmentType: Intern` marks internships |
| smartrecruiters | `{"content":[{name, id, location, releasedDate}]}` | already searched for "intern" |
| oracle | `items[0].requisitionList[{Title, Id, PrimaryLocation, PostedDate}]` | already searched for "internship" |
| eightfold | `data.positions[{name, positionUrl, locations, postedTs}]` | already searched for "intern" |
| jibe | `{"jobs":[{data:{title, city, state, req_id}}]}` | already searched for "intern" |
| workday, phenom | no GET API: open the `page` (search pre-filled with "intern") | pages are JS-heavy; skip if they render empty |

Replace `intern` with `co-op` in a URL's search term to catch co-ops. Big boards
(Greenhouse/Lever/Ashby) return every opening; filter titles yourself.

`snapshot/board.md`, if present, is the Mac board's own shortlist (what is already known
and what the user is applying to). Use it to avoid re-reporting roles.

## 2. What counts as a match (the board's rules, `scripts/board/filters.py`)

**Cycle and type**: internships and co-ops for **Summer 2027** or **Fall 2027**.
- A posting that states **no** start date is kept ("start unspecified").
- A posting that states a different term is dropped: Summer 2026, Fall 2026, Winter/Spring 2027, 2028 terms.
- New-grad / full-time roles are **out** (paused by the user, 2026-11-22).

**Discipline**: software, backend, frontend, full stack, mobile, data, ML/AI, cloud, infra,
platform, security, SRE, quant developer. Not mechanical, civil, electrical, hardware test,
manufacturing, supply chain, process engineering.

**Not interested** (drop even from curated lists):
- Product/program management: product manager/management/owner/analyst/designer, APM, TPM.
- Business roles: business analyst/development/operations, strategy, consulting, finance,
  marketing, sales. Keep them only when the title is clearly software ("Financial Software Engineer").
- Graduate-degree roles: PhD, Master's, MBA or "graduate student" in the title, unless a
  bachelor's is also named ("BS/MS" is fine).
- Seniority: senior, staff, principal, lead, manager, director.

**Location preference**: New Jersey, then New York, then remote US, then the rest of the US.
International-only roles are out.

## 3. Suggested hourly workflow

1. Read `snapshot/board.md` (if present) and your own earlier reports, to know what's already found.
2. Open the small feeds; collect rows that match section 2.
3. Spot-check company boards: prioritise NJ/NY companies and ones the user has applied to
   (`data/applications.md`), then a rotating slice of the rest (don't try all 1,850 in one run).
4. For each new match report: company, title, apply link, location, posting date (or
   "not stated"), cycle, and one line on fit against `profile/master.md`.
5. Never report a role twice; never submit or contact anyone.

## 4. Keeping this file's data current

`config/boards.json` and `config/web_sources.json` are generated on the Mac:

```bash
python scripts/jobboard.py export-boards
```

`scripts/scan.py` is the same scan as code, for any environment that can run Python 3.9+
with internet (the user's Mac, a local agent): `python scripts/scan.py --format md --since-hours 24`.
