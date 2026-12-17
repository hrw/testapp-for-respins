# Fedora QA — Build Test Tracker

A web version of the "Build Test" Google Docs spreadsheet: a **tests × spins** grid per
build, sign-offs per tester (click a cell), notes per spin and per cell, progress per
release. Python + Flask + SQLite, no authentication (an internal tool).

## Layout

- `app.py` — Flask application (routing, API, forms)
- `db.py` — SQLite schema (`qatracker.db`)
- `import_sheet.py` — imports data from the spreadsheet
- `templates/`, `static/` — UI (Jinja2 + vanilla JS)
- `data/sheet.xlsx` — a downloaded copy of the spreadsheet

## Setup

The venv is kept **outside the project** (the project lives on NFS) — in `~/.venvs/respins`:

```bash
python3 -m venv ~/.venvs/respins
~/.venvs/respins/bin/pip install -r requirements.txt
```

## Importing spreadsheet data

The workbook has **122 tabs** (each one is a build test). CSV export only returns a
single tab (`?format=csv&gid=...`), so the importer works on the **`.xlsx` export,
which contains all tabs at once**:

```
https://docs.google.com/spreadsheets/d/<ID>/export?format=xlsx
```

```bash
~/.venvs/respins/bin/python import_sheet.py --url          # downloads the workbook and imports every tab
~/.venvs/respins/bin/python import_sheet.py                # imports data/sheet.xlsx
~/.venvs/respins/bin/python import_sheet.py --tabs 20261215,20261201
~/.venvs/respins/bin/python import_sheet.py --csv data/sheet.csv   # a single tab exported as CSV
~/.venvs/respins/bin/python import_sheet.py --list         # summarize only, no writes
~/.venvs/respins/bin/python import_sheet.py --fresh --url  # wipe the DB, then a full import
```

The importer detects the tab structure on its own: spins from the `ISO:` row, sections
(Live USB/DVD, Live VM, Install VM/Hyper-V/HDD), sign-offs (tester initials), the test
legend and notes (multi-line ones included). The "Master" tab is skipped. Re-importing
a build overwrites its data.

## Running

```bash
./run.sh                        # or: ~/.venvs/respins/bin/python app.py
```

The app listens on http://127.0.0.1:5000 (env vars: `QAT_HOST`, `QAT_PORT`, `QAT_DEBUG`,
`QAT_DB`).

## Usage

- **Releases** — the list of builds with progress (URLs use the build name, e.g.
  `/release/F45-20261215`); the "New release" bar creates another build (by default it
  copies the spins and tests from the most recent one), while "+ New release" on the
  grid copies the structure from the current build and pre-fills the name with today's
  date.
- **Edit structure** (button on the grid) — manage spins (columns) and sections and
  tests (rows) per build: include, remove, rename (global) and reorder; a spin or test
  used by no build disappears entirely.
- **Testers** (top bar) — participation stats: how many builds each tester signed off
  in (a build counts once), their percentage share, total sign-offs and latest build,
  plus Fedora badges for the number of builds tested (steps 1/10/20/30/40/50; artwork:
  Fedora Badges, CC-BY-SA).
- **Grid** — clicking a cell opens a modal: tick testers (sign-off), optionally add a
  cell note (Ctrl+Enter saves, Clear resets). The top bar shows the whole build's
  progress, the bottom row shows per-spin progress. Badge colors are per tester.
- **Notes** — per-spin notes (e.g. `Nik: Can't sign off on updates, 241MB of updates`).
- **Testers** — the people signing off in cells; new ones can also be added from the modal.
- **What the tests mean** — the legend from the spreadsheet.
