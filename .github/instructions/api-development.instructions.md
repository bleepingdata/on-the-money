---
description: Rules for adding or modifying API routes and their CLI equivalents in the On The Money project. Apply when creating, editing, or reviewing API routes, CLI commands, or their tests.
applyTo: "src/otm/web/app.py,tests/test-api.ps1,src/otm/cli.py"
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

## Every Feature Has an API Endpoint, CLI, and Web Page

Every new or changed API capability must be usable through all three application surfaces:

- **API**: expose it through a route in `src/otm/web/app.py` and add or update its test in `tests/test-api.ps1`, as required above.
- **CLI**: provide an equivalent command-line operation so the capability can be used without the web application. Prefer extending the existing `python -m otm <command>` interface in `src/otm/cli.py`; put reusable business logic in the appropriate package module and have both the route and CLI call it. Do not make the CLI call the web API or duplicate its business logic. Add or update focused CLI tests in `tests/`.
- **Web page**: provide a page for viewing and administering the capability: a template extending `base.html`, linked from the nav menu in `base.html`, that loads and changes data through the API endpoints (`otm.fetchJson`, `otm.csrfHeaders`) and uses the shared CSS tokens (no inline styles).

Update the route list in `README.md` when routes are added or removed, and document new CLI commands in its command list. Purely internal changes with no user-visible behaviour are exempt; say so in the summary. A change with an API but no equivalent CLI operation, or with a web page that is not linked from the nav menu, is incomplete.

## Keep the Help Menu Up to Date

Any new or changed route or page that alters what a user sees or does must be reflected in the Help topics in the same change (`src/otm/web/help_topics.py`, `src/otm/web/templates/help/`). See `help.instructions.md`. New help pages also need their route test entry in `tests/test-api.ps1`.

## PostgreSQL Type Casting

When Python code calls a PostgreSQL stored procedure via `psycopg2`, always include explicit type casts in the SQL string:

```python
cur.execute("SELECT bank.my_function(%s::varchar, %s::int)", (name, amount))
```

This prevents `psycopg2` from binding parameters as the `unknown` type, which causes stored procedure resolution failures.
