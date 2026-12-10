# AI Coding Guidelines

This document outlines the coding standards and expectations for AI assistants working on the **On The Money** project.

## API Development

### 1. Testing Requirements
**Rule:** Whenever a new API endpoint (route) is added or modified in `src/otm/web/app.py`, a corresponding test case **must** be created or updated in `tests/test-api.ps1`.

- **Canonical Test Location**: `tests/test-api.ps1`
- **Test Format**: Use the existing PowerShell `Invoke-RestMethod` pattern.
- **Coverage**: 
  - Verify the HTTP status (implicitly handled by `Invoke-RestMethod` throwing on error).
  - Verify the response payload matches the expected output (JSON message or data structure).

### 2. Database Functions
- When adding Python API methods that call PostgreSQL stored procedures, ensure explicit type casting (e.g., `::varchar`, `::int`) is used in the SQL query string within Python. This prevents `psycopg2` from passing parameters as `unknown` types.

### 3. Database Initialization Sync
- Whenever a database object is created, renamed, or deleted, the numeric prefixes in its `sql/` folder must be reviewed so creation order stays correct (`deploy.ps1` runs files in name order).
- This applies to objects defined under `sql/database/`, `sql/schema/`, `sql/tables/`, `sql/sequence/`, `sql/views/` and `sql/functions/`.
- A change that adds or removes a database object is incomplete if its drop script in `drop-scripts/database/` is not updated.

### 4. Database Drop Scripts Sync
**Rule:** Whenever a database object (table, view, function, sequence, schema) is created, renamed, or deleted in `sql/database/`, `sql/schema/`, `sql/tables/`, `sql/sequence/`, `sql/views/`, `sql/functions/`, the corresponding drop script in `drop-scripts/database/` **must** be updated in the same change.

- **Drop Script Location**: `drop-scripts/database/`
- **Drop Order**: Maintain the correct dependency order:
  1. `drop-views.sql` (views first, as they depend on tables)
  2. `drop-functions.sql` (functions second)
  3. `drop-other-objects.sql` (sequences third)
  4. `drop-tables-and-schema.sql` (tables and schemas last)
- **When to Update**: Add a DROP statement when creating a new object; remove the DROP statement when deleting an object; add an updated DROP statement when renaming an object.
- A change that adds or removes a database object is incomplete if the drop scripts do not reflect the new database state.

## Default Data and Obsolete Code

### 5. Default Data Is Initial Data Only
**Rule:** All default data is in the environment's private `accounts-setup\*.json` files (account types, general ledger entry types, banks and bank file formats, import rule types, the chart of accounts, system accounts, the dates calendar and a minimal `rules.json`); there is no default data in `sql/`. It is the initial data of an environment. Deploy only adds missing rows; it never updates or deletes existing ones. Do not add upsert/overwrite behaviour to deploy or `apply-config`; changes to deployed data are made through a separate mechanism (for example application APIs). To move a configuration to another environment, export it (`python -m otm export-config` or **Tools > Export configuration**): it writes a new zip of these same files and never overwrites an existing one. A change to what the files hold is incomplete if `config/export.py` does not export it. A start-up configuration set is a complete template folder, `template\config-sets\<name>\`, laid out like the private folder (`connection_strings.py.template`, `README.md`, `accounts-setup\` holding these files and, optionally, `sample-bank-files\` with sample bank files); an environment starts from exactly one, chosen with `-ConfigSet <name>` on `init-environment.ps1` (default `default-data`), which copies it into the private folder under fixed names whatever the set is called, so `deploy.ps1` and `apply-config` always read `<privatePath>\accounts-setup\` and need no set flag. Other sets, for example `test-data` (for development and test environments only: sample bank accounts, richer rules, its own chart of accounts and sample bank files), are alternatives, not layers on top of the default one, and more (for example per locale) can be added as further folders under `template\config-sets\`. Sets are not exported and have no web page.

### 6. Prefer Clean Code: Flag Obsolete Code
**Preference:** We prefer a repo without unused code (functions, SQL objects, tables, commands, options, imports, files, docs, tests), but nothing is deleted just because it looks unused.
With every change, look at the code touched by it, before and after, highlight anything that is now or may be obsolete (for example code that lost its last caller or something the change replaces), list it in the summary and ask the person whether to remove it. Remove only what they confirm, with its references (scripts, docs, tests, drop-script lines).
Deploy never drops or deletes tables or their data in any environment; removing a table from `sql/` only affects new environments.

### 7. Every Feature Has an API Endpoint and a Web Page
**Rule:** New or changed functionality must be usable through the running application, not only through SQL, the CLI or library code.

- **API endpoint**: a route in `src/otm/web/app.py` exposing the functionality (read and, where it makes sense, create/update/delete), with tests per rule 1.
- **Web page**: a template extending `base.html`, linked from the nav menu in `base.html`, for viewing and administering it. Pages use the API endpoints (`otm.fetchJson`, `otm.csrfHeaders`) rather than duplicating queries, and follow the shared CSS tokens (no inline styles).
- Data that rule 5 leaves out of deploy (lookup types, accounts and so on) is changed through these endpoints and pages.
- Purely internal changes with no user-visible behaviour are exempt; say so in the summary.
- Update the route list in `README.md` when routes are added or removed.
- A change is incomplete if the endpoint or the page is missing.

### 8. Keep the Help Menu Up to Date
**Rule:** The **Help** menu explains how to use the app. Topics are listed in `src/otm/web/help_topics.py` and rendered from `src/otm/web/templates/help/<slug>.html`. With every change that adds, removes or alters something a user sees or does (pages, menu items, routes, import rule types, which accounts a transaction may be linked to, balance sheet lines, import or setup steps, default accounts), update the affected help topics in the same change.

- **Style**: short, contrived worked examples (made-up names and amounts, small debit/credit tables) rather than long explanations. Assume the reader knows basic finance.
- **New feature**: add a section to the closest topic, or a new topic: create `help/<slug>.html` (extend `help/_layout.html`), add it to `TOPICS` in `help_topics.py` and to the topic list in `tests/test-api.ps1`.
- **Removed or renamed feature**: remove or rename it in help and fix any help link that pointed to it.
- **Check the examples** against the real behaviour (menu names, button labels, allowed accounts).
- Purely internal changes with no user-visible behaviour are exempt; say so in the summary.
- Name the help topics you updated in the summary of the change.
- A change is incomplete if the help still describes the old behaviour or omits the new behaviour.

### 9. Keep the Power BI Report Compatible
**Rule:** The Power BI project in `power-bi/` reads the `dimension.*` and `fact.*` views and must work with the code at all times. When a view or table it reads, or one of their columns, is added, renamed, dropped or changes meaning, update `power-bi/on-the-money.SemanticModel/model.bim` and `power-bi/on-the-money.Report/report.json` in the same change and run `python -m unittest tests.test_power_bi`.

- See `.github/instructions/power-bi.instructions.md` and the `power-bi-compatibility` skill.
- The repository is public: no server, IP address, port, database name, user, cached data or real figures in Power BI files. `Server` and `Database` keep their placeholders (`localhost`, `onthemoney`).
- Say in the summary whether the report was refreshed in Power BI Desktop.
- A change is incomplete if the report reads something that no longer exists.

### 10. Run Lean: "the smell of an oily rag"
**Rule:** The app must run on old, modest hardware (a NAS, an old laptop or server, at most 4 GB of RAM and sometimes less, with a slow CPU, shared by PostgreSQL, Flask and the browser). Assume up to 10,000 bank transactions a year kept for many years (50,000+ transactions and 100,000+ ledger entries) when designing and reviewing a change.

- Work in the database in sets, not row by row in a loop; do not repeat work that cannot have changed.
- Index what the code filters, joins, deletes or checks a foreign key by on tables that grow (table script plus a `sql/migrations/` script); a sequential scan per row is a bug. Check slow paths with `EXPLAIN (ANALYZE)` on thousands of rows.
- Bound memory: page and limit results, stream rather than load whole tables or files, release large objects early, and add no caches, background threads, polling or heavy dependencies without a clear need.
- What a user waits for touches only what it needs (one account, one month, the changed rows), not all history. Keep the browser light: no frameworks or build steps, and page long lists.
- Say in the summary how a change that touches data volume was checked (data size, timing, plan), or why it is exempt.
- A change is incomplete if it adds work that grows with the whole history, on a path the user waits for, without an index, a limit or a set-based statement.

### 11. Benchmark Changes That May Affect Performance
**Rule:** `tests/benchmark.py` builds a throwaway database of 50,000 bank transactions, runs the real application against it and checks the budgets of rule 10: **front page summary 2 s, each report 5 s (also the other data pages), each tool 10 s** (every menu action that does work, including import and void).

- It is not part of `python -m unittest discover -s tests`: it needs PostgreSQL (`PGUSER`, `PGPASSWORD`, optionally `PGHOST`, `PGPORT`) and takes a few minutes. It only creates and drops a database whose name contains "benchmark" and never touches an environment or private folder. `--budget-factor 0.25` demands four times more headroom, for old hardware.
- **Ask first:** when a change may affect performance (SQL over transactions, the ledger or the rules, an index, the import, a report, the front page, or a new page, tool or report), ask the person with the ask_user tool whether to run the benchmarks before finishing. Do not run them without asking, and do not skip the question. Report the result table in the summary.
- A new tool, report or data page gets a benchmark in `tests/benchmark.py` in the same change.

## Example Test Pattern
```powershell
$Payload = @{ key = "value" } | ConvertTo-Json
Test-Endpoint -Method "POST" -Path "/your/new/endpoint" -Body $Payload -ExpectedContent "Success Message"
```