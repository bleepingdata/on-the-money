---
description: Rules for adding or modifying API routes in the On The Money project. Apply when creating, editing, or reviewing src/otm/web/app.py or tests/test-api.ps1.
applyTo: "src/otm/web/app.py,tests/test-api.ps1"
---

# On The Money — API Development Rules

## Test Coverage Is Mandatory

Every new or modified route in `src/otm/web/app.py` **must** have a corresponding test case added or updated in `tests/test-api.ps1`.

- **Test file**: `tests/test-api.ps1`
- **Pattern**: Use the existing `Test-Endpoint` PowerShell helper.
- **What to assert**: HTTP success (implicit via `Invoke-RestMethod` throwing on error) and that the response payload matches the expected JSON message or data structure.

### Example

```powershell
$Payload = @{ key = "value" } | ConvertTo-Json
Test-Endpoint -Method "POST" -Path "/your/new/endpoint" -Body $Payload -ExpectedContent "Success Message"
```

A PR or change that adds a route without a test is **incomplete**.

## Every Feature Has an API Endpoint and a Web Page

New or changed functionality must be exposed by a route in `src/otm/web/app.py` (tested per the section above) **and** by a web page for viewing and administering it: a template extending `base.html`, linked from the nav menu in `base.html`, that loads and changes data through the API endpoints (`otm.fetchJson`, `otm.csrfHeaders`) and uses the shared CSS tokens (no inline styles). Purely internal changes with no user-visible behaviour are exempt; say so in the summary. Update the route list in `README.md` when routes are added or removed. A change with an endpoint but no page, or a page that is not linked from the nav menu, is incomplete.

## Keep the Help Menu Up to Date

Any new or changed route or page that alters what a user sees or does must be reflected in the Help topics in the same change (`src/otm/web/help_topics.py`, `src/otm/web/templates/help/`). See `help.instructions.md`. New help pages also need their route test entry in `tests/test-api.ps1`.

## PostgreSQL Type Casting

When Python code calls a PostgreSQL stored procedure via `psycopg2`, always include explicit type casts in the SQL string:

```python
cur.execute("SELECT bank.my_function(%s::varchar, %s::int)", (name, amount))
```

This prevents `psycopg2` from binding parameters as the `unknown` type, which causes stored procedure resolution failures.
