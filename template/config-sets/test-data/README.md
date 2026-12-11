# On The Money - private data for '{{ENVIRONMENT}}'

Sensitive data for the '{{ENVIRONMENT}}' environment (database '{{DATABASE}}').
Lives outside the git repository on purpose.

- Never copy this folder into the repository or add it to a VS Code workspace.
- Do not ask AI assistants to open, read or run anything from here.

This folder started from the `test-data` configuration set (`template\config-sets\test-data` in the repository), for development and test environments only.

| Item | Contents |
|------|----------|
| `connection_strings.py` | Database credentials for the Flask API and deploy; copied to the app folder by `deploy.ps1` |
| `accounts-setup\` | The start-up data, applied by `deploy.ps1`: account types, general ledger entry types, banks and the file formats each bank has for each kind of account, import rule types, a chart of accounts, system accounts, the dates calendar, richer import rules (`rules.json`) and fictional bank accounts named after their bank and kind (ANZ Current, ANZ Credit Card, Kiwibank Mortgage, ...) (`bank-accounts.json`). Only missing rows are ever added; existing data is never changed |
| `init\` | Any other psql scripts, run in file-name order by `deploy.ps1 -Environment {{ENVIRONMENT}}` |
| `sample-bank-files\` | Sample OFX and Excel files, one folder per account, named after it in lower case with hyphens (the account `ANZ Credit Card` has the folder `anz-credit-card`, and its files start with that name too, so a file is matched to its account by eye; this is only a convention for the samples, a real environment keeps its bank files wherever it likes; all dated 2025, unless a test needs another year), stored in the repository with a `.sample` suffix (`*.ofx.sample`, `*.xlsx.sample`) so real bank files, which git ignores, can never be mistaken for them; `init-environment.ps1` drops the suffix when it copies them. Import one with `python -m otm import -e {{ENVIRONMENT}} -a "ANZ Credit Card" -f sample-bank-files\anz-credit-card\<file>` (run it from this folder, or give the full path), or pick files under **Banking > Import bank files** |
| `notes\` | Personal markdown notes |

The `anz-current`, `anz-savings`, `anz-credit-card` and `anz-mortgage` January 2025 files are written to try **Banking > Link matching transfers**: import all four (any order), then run it. Expected result: 5 transfers are linked (500.00 current to savings through the transfer rules; 200.00 current to savings, 300.00 current to the mortgage and 150.00 current to the card, uncategorised on both sides, so both sides move to Cash in Transit; 250.00 current to savings, with the current side already on Cash in Transit by rule and the savings side uncategorised), 7 transactions move to Cash in Transit, and these are left for you: the 160.00 `TO SAVINGS` withdrawal on 27 January (two matching savings deposits, 27 and 28 January: pick one in the transaction window), a 75.00 `TO SAVINGS` withdrawal with no deposit in the savings file, and the 300.00 mortgage payment on 20 January with no withdrawal in the current account's file.

The `ANZ Everyday Excel` and `ANZ Everyday OFX` accounts hold the same three months (Jun to Aug 2025) as monthly files, newest first like ANZ, with transactions processed in a later month than they were made and same-day rows listed against their time of day; the Excel balances chain from the 1,250.00 opening balance, so after importing them the account page's balance must match the bank's on every row.
The file format is described in `environments/README.md` in the repository.
