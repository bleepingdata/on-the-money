# On The Money — Project Instructions

**On The Money** is a personal finance / bookkeeping application backed by a PostgreSQL database, with a Python package `otm` (command line, import and configuration code, and a Flask web app in `src/otm/web/app.py`) and PowerShell tooling for database management.

## Project Layout

| Path | Purpose |
|------|---------|
| `pyproject.toml` | Package metadata and dependencies. Develop with `pip install -e ".[import]"`; tests: `python -m unittest discover -s tests` |
| `src/otm/web/app.py` | Flask app (all routes live here); run with `python -m otm serve` |
| `src/otm/web/templates/` | Jinja2 HTML templates (all extend `base.html`, which holds the nav menu). `help/` holds the Help topics (listed in `src/otm/web/help_topics.py`); keep them up to date (rule 8) |
| `src/otm/web/static/` | `css/theme.css` (design tokens — the only place for raw colours/fonts/spacing), `css/app.css` (components built from tokens), `js/app.js` (shared helpers). No inline styles or hard-coded colours in templates |
| `src/otm/config/` | Environment and start-up data (`accounts-setup`; configuration sets live in `template/config-sets/`): load, validate, seed (insert missing rows only) |
| `src/otm/importing/` | Bank file import (OFX, ANZ Excel) |
| `src/otm/cli.py` | `python -m otm <command>`: `import`, `apply-config`, `export-config`, `serve`. New commands go here, with library code in the subpackages |
| `sql/` | All CREATE scripts (functions, tables, views, sequences, schema). `sql/migrations/` holds manual one-off upgrade scripts for existing databases (not run by `deploy.ps1`) |
| `drop-scripts/database/` | DROP scripts, executed in dependency order |
| `deploy.ps1` | Deploys Python files and runs all CREATE scripts in order (database, schema, tables, sequences, views, functions, start-up data [the private `accounts-setup\*.json`], then init scripts) |
| `init-environment.ps1` | Scaffolds an environment's private data folder (including `connection_strings.py`), which lives OUTSIDE the repo |
| `template/config-sets/` | One folder per start-up configuration set (`default-data`, `test-data`, ...), each laid out like a private folder; `init-environment.ps1 -ConfigSet <name>` copies one (placeholders filled in) to `privatePath`. Must contain no real data |
| `environments/` | Local, git-ignored `*.json` per deploy target: environment `name` + `privatePath` only (connection details live in the private folder's `connection_strings.py`); loaded by `otm-environment.ps1`. `environments/README.md` documents creating one and **must be updated whenever environment config, `init-environment.ps1` or deploy parameters change** |
| `tests/` | `test_*.py` unit tests (`unittest`, no database), `test-api.ps1`, the API integration tests (PowerShell + `Invoke-RestMethod`), and `benchmark.py`, the performance benchmarks against the budgets of rule 10 (rule 11; needs PostgreSQL, not part of the unit tests) |
| `power-bi/` | The Power BI project (`on-the-money.pbip`: model `model.bim`, report `report.json`) that reads the `dimension.*` and `fact.*` views. **It must stay compatible with the database at all times** (rule 9); `tests/test_power_bi.py` checks it |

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

### 5 — Default Data Is Initial Data Only
All default data is in the environment's private `accounts-setup\*.json` files (account types, general ledger entry types, banks and bank file formats, import rule types, the chart of accounts, system accounts, the dates calendar and a minimal `rules.json`); there is no default data in `sql/`. It describes the **initial** data of an environment. Deploy adds what is missing and never updates or deletes existing rows, so re-deploying or editing these files never changes a deployed database. Do not add upsert/overwrite behaviour to deploy or the `apply-config` command. Changes to deployed data (banks, accounts, account types, rules, other types) are a separate mechanism, such as application APIs. To move a configuration to another environment it is exported (`python -m otm export-config -e <environment>` or **Tools > Export configuration**) to a new zip of these same files, never overwriting one: a change to what the files hold is incomplete if `src/otm/config/export.py` does not export it. A start-up configuration set is a complete template folder, `template\config-sets\<name>\`, laid out like the private folder (`connection_strings.py.template`, `README.md`, `accounts-setup\` holding these files and, optionally, `sample-bank-files\` with sample bank files); an environment starts from exactly one, chosen with `-ConfigSet <name>` on `init-environment.ps1` (default `default-data`), which copies it into the private folder under fixed names whatever the set is called, so `deploy.ps1` and `apply-config` always read `<privatePath>\accounts-setup\` and need no set flag. Other sets, for example `test-data` (for development and test environments only: sample bank accounts, richer rules, its own chart of accounts and sample bank files), are alternatives, not layers on top of the default one, and more (for example per locale) can be added as further folders under `template\config-sets\`. Sets are not exported and have no web page.

### 6 — Prefer Clean Code: Flag Obsolete Code
We prefer a repo without unused code (functions, SQL objects, tables, commands, options, imports, files, docs, tests). It is a preference, not a hard rule: nothing is deleted just because it looks unused.

With every change, look at the code touched by it, before and after, and highlight anything that is now or may be obsolete, for example code that lost its last caller, a table nothing reads, a leftover shim, or something the change replaces. List these in the summary of the change and ask the person whether to remove them. Remove only what they confirm, in the same change where practical, along with its references (scripts, docs, tests, drop-script lines).

Deploy never drops or deletes tables or their data in any environment; removing a table from `sql/` only affects new environments.

### 7 — Every Feature Has an API Endpoint and a Web Page
New or changed functionality must be usable through the running application, not only through SQL, the CLI or library code:

- **API endpoint**: a route in `src/otm/web/app.py` that exposes the functionality (read and, where it makes sense, create/update/delete), with tests per rule 1.
- **Web page**: a page (a template extending `base.html`, reachable from the nav menu in `base.html`) for viewing and administering it. Pages load and change data through the API endpoints (`otm.fetchJson`, `otm.csrfHeaders`), not by duplicating queries, and follow the look and feel in the README (shared CSS tokens, no inline styles).
- Data that rule 5 leaves out of deploy (lookup types, accounts and so on) is changed through these endpoints and pages.
- Purely internal changes with no user-visible behaviour (refactors, internal SQL helpers, deploy tooling) are exempt; say so in the summary of the change.
- Update the route list in `README.md` when routes are added or removed.

A change is incomplete if new or changed functionality has no endpoint and page, or only part of them (for example a page that is not linked from the nav menu).

### 8 — Keep the Help Menu Up to Date
The **Help** menu (nav menu in `base.html`) explains how to use the app. Each topic is listed in `src/otm/web/help_topics.py` and rendered from `src/otm/web/templates/help/<slug>.html`. With every change that adds, removes or alters something a user sees or does (pages, menu items, routes, import rule types, which accounts a transaction may be linked to, balance sheet lines, import or setup steps, default accounts), update the affected help topics in the same change.

- **Style**: short, contrived worked examples (made-up names and amounts, small debit/credit tables) rather than long explanations. Assume the reader knows basic finance (debits, credits, a balance sheet).
- **New feature**: add a section to the closest topic, or a new topic: create `help/<slug>.html` (extend `help/_layout.html`), add it to `TOPICS` in `help_topics.py` (this adds it to the menu and index) and to the topic list in `tests/test-api.ps1`.
- **Removed or renamed feature**: remove or rename it in help, and fix any help link that pointed to it.
- **Check the examples** against the real behaviour (menu names, button labels, rules about which accounts are allowed); a wrong example is worse than none.
- Help pages follow the same look and feel as other pages (shared CSS tokens, no inline styles).
- Purely internal changes with no user-visible behaviour (refactors, internal SQL helpers, deploy tooling) are exempt; say so in the summary of the change.
- Name the help topics you updated in the summary of the change.

A change is incomplete if the help still describes the old behaviour or omits the new behaviour.

### 9 — Keep the Power BI Report Compatible
The Power BI project in `power-bi/` reads the `dimension.*` and `fact.*` views, so it must work with the code at all times. Whenever a view or table it reads, or a column of one, is added, renamed, dropped or changes meaning (anything under `sql/views/` or the tables they read, including through a migration), update `power-bi/on-the-money.SemanticModel/model.bim` (table sources, `sourceColumn`s, relationships) and `power-bi/on-the-money.Report/report.json` (visuals and filters) in the same change, and run `python -m unittest tests.test_power_bi`.

- Follow `.github/instructions/power-bi.instructions.md` and the `power-bi-compatibility` skill (`.github/skills/`). Relationships for keys that can repeat are many-to-one.
- The repository is public: Power BI files hold no server, IP address, port, database name, user, cached data or real figures. The `Server` and `Database` parameters keep their placeholders (`localhost`, `onthemoney`); never commit values saved from Power BI Desktop.
- Say in the summary whether the report was refreshed in Power BI Desktop; if not, list the pages to check.

A change is incomplete if a view or column change leaves the report reading something that no longer exists.

### 10 — Run Lean: "the smell of an oily rag"
The app must run on old, modest hardware: a NAS, an old laptop or an old server, with at most 4 GB of RAM (sometimes less) and a slow CPU, shared by PostgreSQL, Flask and the browser. Design and review every change with that in mind; assume a database of up to 10,000 bank transactions a year kept for many years (so 50,000+ transactions and 100,000+ ledger entries), not the handful in the samples.

- **Work in the database, in sets.** One SQL statement over many rows beats thousands of function calls from a PL/pgSQL or Python loop. Do not repeat work that cannot have changed (for example reposting every transaction when only a few can be affected).
- **Index what the code filters, joins, deletes or checks a foreign key by**, on every table that grows (transactions, the general ledger, splits, links). Add the index in the table script (`create index if not exists`, see rule 3) and, for an existing database, in a `sql/migrations/` script. A sequential scan once per row is a bug. Check slow paths with `EXPLAIN (ANALYZE)` on thousands of rows.
- **Bound memory.** Page and limit results, never read a whole table or file into memory when a cursor, `LIMIT` or streaming will do, release large objects (file bytes, data frames) as soon as they are loaded, and add no in-process caches, background threads, polling or heavy dependencies without a clear need.
- **Keep what a user waits for short.** A button should touch only what it needs (one account, one month, the changed rows), not all history.
- **Keep the browser light:** no frameworks or build steps, and no building thousands of DOM nodes at once (page the results).
- **Say how it was checked** in the summary of any change that touches data volume: the data size, the timing and the plan, or why the change is exempt.

A change is incomplete if it adds work that grows with the whole history, on a path the user waits for, without an index, a limit or a set-based statement.

### 11 — Benchmark Changes That May Affect Performance
`tests/benchmark.py` checks the performance budgets of rule 10. It builds a throwaway database of 50,000 bank transactions (five years at 10,000 a year), runs the real application against it and times what a person waits for:

| Kind | Budget | What |
|------|--------|------|
| Front page summary | 2 s | the page and the data it loads |
| Report | 5 s | each report, and the other data pages (a bank account's month, search, chart of accounts, rules) |
| Tool | 10 s | every menu action that does work: add a rule and run the rules, run monthly population, link matching transfers, export configuration, import a file, void an import |

- **It is not part of the normal test run** (`python -m unittest discover -s tests`): it needs PostgreSQL (`PGUSER` and `PGPASSWORD`, optionally `PGHOST` and `PGPORT`) and takes a few minutes. It only creates and drops a database whose name contains "benchmark" (default `otm_benchmark`) and never touches an environment or a private folder. `--budget-factor 0.25` demands four times more headroom, as a stand-in for old hardware when run on a fast machine.
- **Ask first.** When a change may affect performance (SQL over transactions, the ledger or the rules, an index, the import, a report, the front page, or a new page, tool or report), **ask the person with the ask_user tool whether to run the benchmarks** before finishing the change. Do not run them without asking, and do not skip the question. Report the result table in the summary.
- **Keep it in step.** A new tool, report or data page gets a benchmark in `tests/benchmark.py` in the same change, under the right kind, so its budget is checked from then on.
