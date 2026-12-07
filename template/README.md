# On The Money - private data for '{{ENVIRONMENT}}'

Sensitive data for the '{{ENVIRONMENT}}' environment (database '{{DATABASE}}').
Lives outside the git repository on purpose.

- Never copy this folder into the repository or add it to a VS Code workspace.
- Do not ask AI assistants to open, read or run anything from here.

| Item | Contents |
|------|----------|
| `connection_strings.py` | Database credentials for the Flask API and deploy; copied to the app folder by `deploy.ps1` |
| `default-data\` | The only default data, applied by `deploy.ps1`: account types, general ledger entry types, import rule types, the starting chart of accounts, system accounts, the dates calendar, `rules.json` (starting import rules) and `bank-accounts.json` (your bank accounts, the ledger accounts they post to, opening balances, and where their bank files are dropped). Only missing rows are ever added; existing data is never changed |
| `init\` | Any other psql scripts, run in file-name order by `deploy.ps1 -Environment {{ENVIRONMENT}}` |
| `bank-exports\` | Incoming folders named by `incomingFolder` in `default-data\bank-accounts.json`; drop OFX/Excel files here and run `python -m otm import -e {{ENVIRONMENT}}` |
| `notes\` | Personal markdown notes |

`default-data\bank-accounts.json` starts out with fictional "Tractor Bank" accounts. Replace them with your own before the first deploy: default data is only applied once and later edits do not change a deployed database.
The file format is described in `environments/README.md` in the repository.
