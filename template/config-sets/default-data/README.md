# On The Money - private data for '{{ENVIRONMENT}}'

Sensitive data for the '{{ENVIRONMENT}}' environment (database '{{DATABASE}}').
Lives outside the git repository on purpose.

- Never copy this folder into the repository or add it to a VS Code workspace.
- Do not ask AI assistants to open, read or run anything from here.

This folder started from the `default-data` configuration set (`template\config-sets\default-data` in the repository).

| Item | Contents |
|------|----------|
| `connection_strings.py` | Database credentials for the Flask API and deploy; copied to the app folder by `deploy.ps1` |
| `accounts-setup\` | The start-up data, applied by `deploy.ps1`: account types, general ledger entry types, banks and the file formats each bank has for each kind of account, import rule types, the starting chart of accounts, system accounts, the dates calendar and `rules.json` (starting import rules: a Bank Fee rule and about 1,900 low-priority NZ keyword rules for everyday spending: groceries, eating out, transport, health, house, utilities, insurance, shopping, entertainment, travel, pets, education, gifts and tax). Add your own `bank-accounts.json` (your bank accounts, the ledger accounts they post to and opening balances), or add the accounts in the app. Only missing rows are ever added; existing data is never changed |
| `init\` | Any other psql scripts, run in file-name order by `deploy.ps1 -Environment {{ENVIRONMENT}}` |
| `notes\` | Personal markdown notes |

Bank files are imported in the app (**Banking > Import bank files**) or one at a time with `python -m otm import -e {{ENVIRONMENT}} -a "<bank account>" -f <file>`; keep the files wherever you like.
There is no `accounts-setup\bank-accounts.json` to start: you can create it with your own bank accounts before the first deploy (the start-up data is only applied once and later edits do not change a deployed database), or add the accounts under **Setup > Bank accounts**.
The file format is described in `environments/README.md` in the repository.
