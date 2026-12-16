# Configuration

Everything personal lives in a small set of files that Git ignores. Tracked `.example` files show the expected shape. See [Architecture](../../../../docs/architecture.md) for the user layer versus system layer.

## Files at a glance

| File | Holds | Required |
|---|---|---|
| `config/profile.yml` | Identity, targets, constraints, logistics | Yes |
| `config/board.json` | Home point, preferred states, labels, LinkedIn geographies | Recommended |
| `cv.md` | Canonical resume facts | Yes, for resumes |
| `profile/master.md` | Detailed evidence bank | Yes, for resumes |
| `profile/resume-variants.md` | Ordering and emphasis rules per role type | Optional |
| `profile/technical-skills.tex` | One hardcoded Technical Skills block | Optional |
| `config/companies.json` | Career sites to watch; falls back to `config/companies.example.json` | Optional |
| `data/*.md` | Application tracker, pipeline queue, reminders | Yes |

## `config/profile.yml`

Add only facts you are comfortable storing on your own computer:

- full name, professional email, phone number, city/state, and timezone;
- LinkedIn, GitHub, portfolio, and personal-site URLs;
- target roles, industries, locations, seniority, and preferred company types;
- work authorization and whether sponsorship is needed;
- graduation date, degree status, availability, relocation preferences, and onsite policy;
- optional compensation expectations, notice period, and deal-breakers.

Do not guess legal or demographic information. Keep disability, race, gender, veteran status, and other voluntary self-identification answers out of the profile unless you deliberately want them stored.

## `config/board.json`

Controls how the board ranks location. Coordinates are used only for local distance ranking.

| Key | Meaning | Default |
|---|---|---|
| `home.latitude`, `home.longitude`, `home.label` | Your home point | Center of the US, "Home" |
| `primary_state`, `primary_label` | State code ranked first, and its display name | Empty |
| `secondary_state`, `secondary_label` | State code ranked second, and its display name | Empty |
| `linkedin_geos` | LinkedIn search geographies, in priority order | `["United States"]` |
| `jobspy_locations` | Indeed search locations as `["City, ST", miles]` pairs; a nationwide search is always added | `[]` |

Without this file the board still works; it ranks the whole US by distance from the default point.

## `cv.md`

The canonical resume facts:

- education, dates, GPA only if you want it used;
- employment and volunteer experience;
- projects, technologies, and links;
- verified metrics and outcomes;
- awards, certifications, publications, or leadership.

## `profile/master.md`

The detailed evidence bank. Add more context than fits on a resume:

- what you personally built, fixed, tested, or owned;
- team size, users, scale, latency, cost, accuracy, or adoption metrics;
- architecture and technology choices;
- difficult bugs, tradeoffs, failures, and lessons;
- stakeholder collaboration and customer outcomes;
- facts that must never be exaggerated or inferred.

## `profile/resume-variants.md`

Ordering rules and role-specific emphasis: which experience must always appear, what can be omitted, and which projects best support backend, frontend, data, AI, or systems roles.

## `profile/technical-skills.tex` (optional)

Copy `profile/technical-skills.example.tex` if you want `check-resume` to require one hardcoded Technical Skills block on every resume.

## Recruiting cycles

`scripts/board/filters.py` decides which postings are in scope. `TARGET_CYCLES` currently admits Summer 2027 and Fall 2027 internships and co-ops. Edit it to match your own graduation timeline. The rules are explained in [Filtering](../../board/references/filtering.md).

## Privacy

Real profile data, application history, job descriptions, reports, databases, and generated resumes are all matched by `.gitignore`. Do not remove those rules unless you deliberately want private career data in a remote repository.
