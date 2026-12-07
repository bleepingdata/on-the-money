---
description: Rules for keeping the Power BI report compatible with the database and free of environment specific data. Apply when creating, editing, or reviewing anything under power-bi/, the dimension.* and fact.* views or the tables they read under sql/, or drop-scripts/.
applyTo: "power-bi/**,sql/views/**,sql/tables/**,drop-scripts/**,tests/test_power_bi.py"
---

# On The Money — Power BI Compatibility Rules

The Power BI project in `power-bi/` (`on-the-money.pbip`, a model `on-the-money.SemanticModel/model.bim` and a report `on-the-money.Report/report.json`) reads the `dimension.*` and `fact.*` views. **It must stay compatible with the code at all times**: a change that breaks it is incomplete, the same as a missing drop script.

## 1 — Change the report in the same change as the database

Update the Power BI model and report in the same change whenever you:

- add, rename or drop a `dimension.*` or `fact.*` view, or a table a model table reads (for example `dimension.dates`);
- add, rename, drop or change the type of a column of those views;
- change what a view means (for example which accounts it includes), because the visuals' titles and filters may then be wrong.

What to change:

| Event | Power BI change |
|-------|-----------------|
| View or column renamed | Update the table's Power Query source (`Item="..."`) and the column's `sourceColumn` in `model.bim`. Keep the Power BI table or column name unless you also update every visual, filter and relationship that uses it in `report.json` |
| View or column dropped | Remove or repoint the table, its relationships and every visual that uses it, or replace it with a Power Query step over a view that exists |
| View or column added and useful for reporting | Add the table and its relationships to `model.bim`, or say in the summary why it is not in the report |
| Keys change (a view can now repeat a key) | Check the relationship cardinality: a fact table's key to a dimension or another fact must be many-to-one, never one-to-one unless the key is guaranteed unique |

Edit `model.bim` and `report.json` as text with minimal diffs (they are large JSON files that Power BI Desktop rewrites): change only the lines concerned, and keep them valid JSON.

## 2 — Check it

Run `python -m unittest tests.test_power_bi` (also part of `python -m unittest discover -s tests`). It needs no database and fails when:

- a model table reads a view or table that `sql/` does not create;
- a model column is not in its source view;
- a visual or filter in the report refers to a table the model does not have;
- a connection parameter is not its placeholder, or an IP address is in a Power BI file.

If you cannot open Power BI Desktop to refresh the report, say so in the summary and list the pages to check. Never claim the report was refreshed unless it was.

## 3 — No environment specific or private data

This repository is public.

- Connection details are the `Server` and `Database` parameters in `model.bim`. Their committed values are the placeholders `localhost` and `onthemoney`. Never commit a real host, IP address, port, database name or user.
- Never commit cached data (`.pbi/cache.abf`, `.pbi/localSettings.json`, `.pbi/unappliedChanges.json` are git-ignored), exported data, screenshots of real figures, or hard-coded real values (account numbers, names of banks, employers, holdings) in visuals, filters or text boxes. Use the generic account names from the template chart of accounts.
- Never read, list or search the private folders to build or test the report (see rule 0 in `CLAUDE.md`).
- A secret that was committed stays in the history: tell the person. History is not rewritten in this repository, so anything real that was committed (a password, a token) must be changed at its source.

## Review Checklist

- [ ] Every view or column added, renamed or dropped under `sql/` is reflected in `model.bim` and `report.json`
- [ ] Relationships stay many-to-one wherever a key can repeat
- [ ] `python -m unittest tests.test_power_bi` passes
- [ ] No server, port, database name, IP address or real data in any Power BI file
- [ ] `README.md` ("Power BI report") still describes the project
- [ ] The summary says whether the report was refreshed in Power BI Desktop
