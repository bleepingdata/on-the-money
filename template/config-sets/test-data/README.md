# On The Money - private data for '{{ENVIRONMENT}}'

Sensitive data for the '{{ENVIRONMENT}}' environment (database '{{DATABASE}}').
Lives outside the git repository on purpose.

- Never copy this folder into the repository or add it to a VS Code workspace.
- Do not ask AI assistants to open, read or run anything from here.

This folder started from the `test-data` configuration set (`template\config-sets\test-data` in the repository), for development and test environments only.

| Item | Contents |
|------|----------|
| `connection_strings.py` | Database credentials for the Flask API and deploy; copied to the app folder by `deploy.ps1` |
| `accounts-setup\` | The start-up data, applied by `deploy.ps1`: account types, general ledger entry types, import rule types, a chart of accounts, system accounts, the dates calendar, richer import rules (`rules.json`) and fictional "Tractor" bank accounts (`bank-accounts.json`). Only missing rows are ever added; existing data is never changed |
| `init\` | Any other psql scripts, run in file-name order by `deploy.ps1 -Environment {{ENVIRONMENT}}` |
| `sample-bank-files\` | Sample OFX and Excel files, one folder per Tractor account, stored in the repository with a `.sample` suffix (`*.ofx.sample`, `*.xlsx.sample`) so real bank files, which git ignores, can never be mistaken for them; `init-environment.ps1` drops the suffix when it copies them. Import one with `python -m otm import -e {{ENVIRONMENT}} -a "Tractor Card" -f sample-bank-files\tractor-card\<file>` (run it from this folder, or give the full path), or pick files under **Tools > Import bank files** |
| `notes\` | Personal markdown notes |

The `Tractor Everyday Excel` and `Tractor Everyday OFX` accounts hold the same three months (Nov 2026 to Jan 2027) as monthly files, newest first like ANZ, with transactions processed in a later month than they were made and same-day rows listed against their time of day; the Excel balances chain from the 1,250.00 opening balance, so after importing them the account page's balance must match the bank's on every row.
The file format is described in `environments/README.md` in the repository.
