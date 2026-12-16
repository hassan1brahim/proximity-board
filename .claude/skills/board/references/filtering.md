# Filtering

Two things decide whether a posting reaches the board: its recruiting cycle and its role.

## Recruiting cycles

`classify()` in `scripts/board/filters.py` sorts every posting into a kind and a
cycle, and the scrapers, the retire pass and the rendered board all call it:

| Cycle | Admits |
|---|---|
| Summer 2027 | internships and co-ops stating Summer 2027 |
| Fall 2027 | internships and co-ops stating Fall 2027 |
| Spring 2028 | **paused since 2026-11-22.** New-grad full-time roles stating a 2028 start or a December/Winter 2027 grad date. To switch it back on, add `SPRING_2028` to `TARGET_CYCLES`, `FULLTIME` to `BoardConfig.kinds`, and `simplify_newgrad vansh_newgrad` to the refresh scripts |
| Start unspecified | anything above with **no** stated start date: kept, never dropped |

A stated date outside those windows (Fall 2026, Winter 2027, a "New Grad - Summer 2027" start before
graduation) rejects the posting. "2027 Start" on a new-grad role is ambiguous and stays unspecified.
Full-time roles need an early-career signal (new grad, entry level, junior, university graduate,
"Engineer I") or a new-grad feed; "Engineer II" and up are out. New-grad feeds drop PhD- or
Master's-only rows. The board's **Cycle** selector filters on the same classification.

Summer and undated internships keep their dedupe key; Fall-only roles and new-grad roles get their
own, and the fuzzy cross-source match will not merge postings whose kind or stated cycles conflict.
Rows stored before this change keep their key when the same link reappears.

## Role guards

Two independent guards, because no source is trustworthy alone:

1. **Category** must be Software or AI/ML/Data where the source provides one.
2. **Title** must contain an engineering role word, and must not match the seniority or
   non-engineering-discipline excludes.

Category alone is too loose: Simplify files business roles like "Revenue Management Intern" under
`AI/ML/Data`. Title alone is too loose in the other direction. Both must agree.

Tune the rules in `scripts/board/filters.py`. Edit `TARGET_CYCLES` there to match your own graduation timeline.

## Notes

- Feeds without a category (LinkedIn, company ATS boards, vansh) must carry a software/data/AI word in
  the title (`TECH_TITLE` in `scripts/board/filters.py`); "Engineering Intern" alone is usually
  structural, process or mining work.
- Every refresh retires untouched `NEW` rows that the current filter rejects (`FILTERED_OUT`), so a
  filter fix applies to old rows too. Saved rows and anything past `NEW` are never touched.

## See also

[Sources](sources.md) · [Configuration](../../setup/references/configuration.md)
