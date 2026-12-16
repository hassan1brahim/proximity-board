# Architecture

## Two layers

The repository separates private user state from reusable machinery. Real user-layer files are ignored by Git; tracked `.example` files document the expected shape. The full file list is in [`DATA_CONTRACT.md`](../DATA_CONTRACT.md).

- **User layer**: `cv.md`, `config/profile.yml`, `profile/master.md`, `data/*.md`, `jds/`, `reports/`, `output/`. Do not overwrite these during updates.
- **System layer**: `AGENTS.md`, `modes/`, `scripts/`, `templates/`, `tools/`, `docs/`. These define behavior and can improve over time.

Personalization goes in the user layer. System behavior goes in the system layer.

## Layout

| Path | Purpose |
|---|---|
| `AGENTS.md`, `CLAUDE.md` | Agent routing and safety rules |
| `DATA_CONTRACT.md` | Private user layer versus reusable system layer |
| `config/*.example.*` | Safe configuration templates |
| `profile/*.example.*` | Evidence-bank templates |
| `data/*.example.md` | Empty tracking templates |
| `modes/` | Playbooks for evaluation, resumes, applications, tracking and more |
| `scripts/jobboard.py` | Discovery, tracking, local server and analytics CLI |
| `scripts/jobops.py` | Intake, fetching, tracker and resume validation CLI |
| `scripts/board_mcp.py` | MCP server exposing board search and status tools |
| `scripts/board/` | The board engine (below) |
| `templates/resume.tex` | ATS-readable LaTeX starting point |
| `tools/jd_fetcher/` | Deterministic job-description fetcher |
| `tools/workday-assistant/` | Review-first Workday autofill extension |
| `tests/` | Unit tests (`python -m unittest discover -s tests`) |

## The board engine (`scripts/board/`)

| Module | Purpose |
|---|---|
| `sources/` | One module per job source |
| `geo.py` | Location parsing, tiers and distance |
| `filters.py` | Kind, recruiting cycle and discipline rules (`classify()`) |
| `store.py` | SQLite store, dedupe and status |
| `scoring.py` | The 0 to 100 priority score |
| `describe.py` | Description fetching |
| `render.py` | The HTML board |
| `notify.py` | macOS notifications |
| `health.py` | Board health ledger |
| `discover.py`, `web_catalog.py` | Learning company boards, and exporting source catalogs |
| `config.py` | Reads the private `config/board.json` |

Generated and private output lives in `data/board.db` and `output/board.html`.

## Dedupe

Dedupe uses normalized company and title values, aliases, ATS requisition IDs, and direct ATS URLs. Add genuine trade-name aliases to `COMPANY_ALIASES` in `scripts/board/store.py` as they appear.
