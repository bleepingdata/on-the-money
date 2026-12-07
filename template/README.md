# On The Money - private data for '{{ENVIRONMENT}}'

Sensitive data for the '{{ENVIRONMENT}}' environment (database '{{DATABASE}}').
Lives outside the git repository on purpose.

- Never copy this folder into the repository or add it to a VS Code workspace.
- Do not ask AI assistants to open, read or run anything from here.

| Item | Contents |
|------|----------|
| `connection_strings.py` | Database credentials for the Flask API and deploy; copied to the app folder by `deploy.ps1` |
| `default-data\` | The only default data, applied by `deploy.ps1`: account types, general ledger entry types, import rule types, the starting chart of accounts, system accounts, the dates calendar and `rules.json` (a minimal set of starting import rules). Add your own `bank-accounts.json` (your bank accounts, the ledger accounts they post to, opening balances, and where their bank files are dropped). Only missing rows are ever added; existing data is never changed |
| `test-data\` | Only copied with `init-environment.ps1 -TestData`, for development and test environments: fictional "Tractor" bank accounts (`bank-accounts.json`), richer import rules, its own `chart-of-accounts.json` (it starts as a copy of the default one and may diverge) and sample OFX and Excel files under `bank-exports\`, stored with a `.sample` suffix (`*.ofx.sample`, `*.xlsx.sample`) so real bank files, which git ignores, can never be mistaken for them; `init-environment.ps1 -TestData` drops the suffix when it copies them. Applied after the default data by `deploy.ps1 -TestData` or `python -m otm apply-test-data`. The `Tractor Everyday Excel` and `Tractor Everyday OFX` accounts hold the same three months (Nov 2026 to Jan 2027) as monthly files, newest first like ANZ, with transactions processed in a later month than they were made and same-day rows listed against their time of day; the Excel balances chain from the 1,250.00 opening balance, so after importing them the account page's balance must match the bank's on every row |
| `init\` | Any other psql scripts, run in file-name order by `deploy.ps1 -Environment {{ENVIRONMENT}}` |
| `bank-exports\` | Incoming folders named by `incomingFolder` in `default-data\bank-accounts.json` or `test-data\bank-accounts.json`; drop OFX/Excel files here and run `python -m otm import -e {{ENVIRONMENT}}` |
| `notes\` | Personal markdown notes |

There is no `default-data\bank-accounts.json` to start: create it with your own bank accounts before the first deploy (default data is only applied once and later edits do not change a deployed database). The fictional "Tractor" accounts are in `test-data\`.
The file format is described in `environments/README.md` in the repository.
