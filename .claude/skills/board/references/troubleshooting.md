# Troubleshooting

Common surprises and their fixes.

## Gotchas

- **`recompute`, not `refresh`, after a geo change.** Stored rows keep the distance computed when
  they were scraped. `jobboard recompute` re-derives tier/distance/label for every row from its
  stored locations with no network access. Without it two rows for the same city disagree.
- **Descriptions are never overwritten** by a refresh, so re-running refresh is cheap and safe.
- Dedupe uses normalized company/title values, aliases, ATS requisition IDs, and direct ATS URLs.
  Add genuine trade-name aliases to `COMPANY_ALIASES` in `store.py` as they appear.
- **LinkedIn will 429.** Each request waits out a 429 twice (20s, then 60s) before the source stops
  early and records it in the note rather than failing the run. If `jobboard status` shows LinkedIn kept 0 with "stopped early", wait a few hours.
- **Notifications need permission once.** macOS asks the first time; if it is denied, `osascript`
  fails silently forever after.

## See also

[Using the board](../SKILL.md) · [Automation](automation.md) · [Maintenance](../../../../docs/MAINTENANCE.md)
