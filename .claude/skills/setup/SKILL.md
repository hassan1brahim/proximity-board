---
name: setup
description: Set up this workspace for a new user, from clone to a running board. Use when the user is new to the repo, says "set this up", "get started", or when `python scripts/jobops.py doctor` reports missing files or the board has no data.
---

# Set up Proximity Board

Goal: a working private workspace and a populated board, in about 15 minutes. Ask only for what you cannot read from the repo. Never invent personal facts, and never ask for passwords, government IDs or demographic answers.

## 1. Check prerequisites

- Python 3 and Git are required. `tectonic`, `pdfinfo` and `pdftotext` are needed only for resume validation; offer to install them, do not assume.
- macOS is needed only for scheduled jobs. Skip that step on other systems.

## 2. Create the private files

```bash
cp config/profile.example.yml config/profile.yml
cp config/board.example.json config/board.json
cp cv.example.md cv.md
cp profile/master.example.md profile/master.md
cp profile/resume-variants.example.md profile/resume-variants.md
cp data/applications.example.md data/applications.md
cp data/pipeline.example.md data/pipeline.md
cp data/reminders.example.md data/reminders.md
```

All of these are ignored by Git. Confirm with `git status` that none shows up as untracked. If one does, stop and fix `.gitignore` before writing any personal data.

## 3. Fill them in with the user

Work through [references/configuration.md](references/configuration.md). Priorities, in order:

1. `config/board.json`: home coordinates, primary and secondary state, labels. Ask for a city, then look up coordinates yourself.
2. `config/profile.yml`: name, contact, links, target roles, graduation date, work authorization.
3. `cv.md` and `profile/master.md`: have the user paste their resume, then interview them for detail. Record only facts they state.
4. `TARGET_CYCLES` in `scripts/board/filters.py`: set the recruiting cycles to the user's graduation timeline.

## 4. Verify

```bash
python scripts/jobops.py doctor
python -m unittest discover -s tests
```

Fix every `doctor` failure before continuing. If a test fails on a fresh clone, report it; do not edit tests to make them pass.

## 5. First board run

```bash
python scripts/jobboard.py refresh
python scripts/jobboard.py describe --limit 25
python scripts/jobboard.py serve
```

`refresh` takes several minutes. Then open `http://localhost:8765` and show the user their top roles. Run `python scripts/jobboard.py status` and tell them which sources came back blocked.

## 6. Optional: scheduling and agent access

Offer these, do not install without a yes:

- Scheduled refreshes on macOS: see the `board` skill's [automation reference](../board/references/automation.md). Run `python scripts/jobboard.py notify --mark-seen` first.
- The MCP server, so an agent can query the board: same reference.

## Done when

`doctor` passes, the board shows real roles ranked near the user's home point, and the user knows how to start the board (`serve`) and where their private files live.
