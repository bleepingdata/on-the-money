# On The Money — Project Instructions

**On The Money** is a personal finance / bookkeeping application backed by a PostgreSQL database, with a Python package `otm` (command line, import and configuration code, and a Flask web app in `src/otm/web/app.py`) and PowerShell tooling for database management.

## Project Layout

| Path | Purpose |
|------|---------|
| `pyproject.toml` | Package metadata and dependencies. Develop with `pip install -e ".[import]"`; tests: `python -m unittest discover -s tests` |
| `src/otm/web/app.py` | Flask app (all routes live here); run with `python -m otm serve` |
| `src/otm/web/templates/` | Jinja2 HTML templates (all extend `base.html`, which holds the nav menu) |
| `src/otm/web/static/` | `css/theme.css` (design tokens — the only place for raw colours/fonts/spacing), `css/app.css` (components built from tokens), `js/app.js` (shared helpers). No inline styles or hard-coded colours in templates |
| `src/otm/config/` | Environment, `bank-accounts.json` and default-data configuration (load, validate, apply) |
| `src/otm/importing/` | Bank file import (OFX, ANZ Excel) |
| `src/otm/cli.py` | `python -m otm <command>`: `import`, `apply-default-data`, `apply-bank-accounts`, `serve`. New commands go here, with library code in the subpackages |
| `sql/` | All CREATE scripts (functions, tables, views, sequences, schema) |
| `drop-scripts/database/` | DROP scripts, executed in dependency order |
| `deploy.ps1` | Deploys Python files and runs all CREATE scripts in order (database, schema, tables, sequences, views, functions, default data [private `default-data\*.json`, then `sql/default-data/`], then private `bank-accounts.json` and init scripts) |
| `init-environment.ps1` | Scaffolds an environment's private data folder (including `connection_strings.py`), which lives OUTSIDE the repo |
| `template/` | Starting content for a new environment's private folder; `init-environment.ps1` copies it (placeholders filled in) to `privatePath`. Must contain no real data |
| `environments/` | Local, git-ignored `*.json` per deploy target: environment `name` + `privatePath` only (connection details live in the private folder's `connection_strings.py`); loaded by `otm-environment.ps1`. `environments/README.md` documents creating one and **must be updated whenever environment config, `init-environment.ps1` or deploy parameters change** |
| `tests/` | `test_*.py` unit tests (`unittest`, no database) and `test-api.ps1`, the API integration tests (PowerShell + `Invoke-RestMethod`) |

## Critical Rules

### 0 — Private Data Is Off-Limits
Sensitive data (bank details, bank files, personal notes) lives in per-environment private folders (located by `privatePath` in the environment's git-ignored `environments/*.json`), outside this repo. Every `deploy.ps1` run requires `-Environment`, which selects that JSON file; connection details and the password are in `connection_strings.py` in the private folder. AI assistants must never read, list, search, copy or run anything from the private folders, and must not echo their contents. Don't ask the user to paste their contents; point them to run `deploy.ps1` / import scripts themselves.

### 1 — API Tests Are Mandatory
Every new or modified route in `src/otm/web/app.py` **must** have a matching test case added or updated in `tests/test-api.ps1`. Use the `Test-Endpoint` helper already defined in that file.

```powershell
$Payload = @{ key = "value" } | ConvertTo-Json
Test-Endpoint -Method "POST" -Path "/your/new/endpoint" -Body $Payload -ExpectedContent "Success Message"
```

### 2 — PostgreSQL Type Casting in Python
When calling stored procedures via `psycopg2`, always use explicit type casts in the SQL string (e.g. `::varchar`, `::int`) to prevent parameters being passed as `unknown`.

### 3 — Database Init Sync
Any time a database object is created, renamed, or deleted under `sql/`, use numeric prefixes where creation order matters. `deploy.ps1` discovers files by folder, so no script list needs updating.

### 4 — Drop Script Sync
Any time a database object is created, renamed, or deleted under `sql/`, update the appropriate file in `drop-scripts/database/`:

| Drop file | Object types |
|-----------|-------------|
| `drop-views.sql` | Views (first — depend on tables) |
| `drop-functions.sql` | Functions |
| `drop-other-objects.sql` | Sequences |
| `drop-tables-and-schema.sql` | Tables and schemas (last) |

A change is incomplete if the drop scripts do not reflect the new database state.
