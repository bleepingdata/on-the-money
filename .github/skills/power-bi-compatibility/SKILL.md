---
name: power-bi-compatibility
description: Keep the On The Money Power BI report compatible with the database. Use when adding, renaming or dropping a dimension.* or fact.* view or one of its columns, when changing what a report view returns, or when editing anything under power-bi/.
---

# Power BI compatibility

The report in `power-bi/` reads the `dimension.*` and `fact.*` views, so it breaks whenever a view or column it uses changes. Follow `.github/instructions/power-bi.instructions.md`; this is the working checklist.

1. **Find what the report uses.** Search `power-bi/on-the-money.SemanticModel/model.bim` for the view's name (`Item="<view>"`) and the column's name, and `power-bi/on-the-money.Report/report.json` for the Power BI table name (visuals and filters store it as `Entity` inside escaped JSON strings).
2. **Change the model.** Update the table's Power Query source and `sourceColumn`s. Keep Power BI table and column names stable unless you also change every use in `report.json` and every relationship in `model.bim`. For a dropped view, repoint or remove the table, its relationships (and its `LocalDateTable_*` date table), and the visuals that use it.
3. **Check relationships.** A key that can repeat (for example a transfer or a split with more than two ledger lines) needs a many-to-one relationship, not one-to-one.
4. **Keep the file valid.** `model.bim` and `report.json` are large JSON files: make small text edits, not whole-file rewrites, and keep them valid.
5. **Run the check:** `python -m unittest tests.test_power_bi` (then the full `python -m unittest discover -s tests`).
6. **Keep the repo clean.** Connection details are the `Server` and `Database` parameters and must stay the placeholders `localhost` and `onthemoney`. No IP addresses, ports, real names or figures in any Power BI file. Never read the private folders.
7. **Summarise:** name the tables and visuals changed, and say whether the report was refreshed in Power BI Desktop. If it was not, list the pages to check.
