# on-the-money

A home accounting database for personal banking analysis. Designed for use with ANZ and Kiwibank export files.

## Features

- **Data Import**: Python scripts to import banking files (Excel, OFX) into a PostgreSQL database.
- **Categorization**: Automated rule-based categorization of transactions.
- **Reporting**: Summary tables and views for month-based reporting.
- **API**: A small Flask API for summary generation and account/rule endpoints.

## Supported Formats

- **ANZ**: Excel (`.xls` / `.xlsx`), OFX
- **Kiwibank**: OFX

## Prerequisites

- **Python**: 3.10+
- **PostgreSQL**: 10.4+
- **PowerShell**: Required for the repository setup and test scripts on Windows.
- **Python packages**: declared in [pyproject.toml](pyproject.toml): `flask` and `psycopg2-binary`, plus the `import` extra (`pandas`, `openpyxl`, `xlrd`, `ofxparse`) for importing bank files.

## Code layout

The Python code is one installable package, `otm`, under [src/otm](src/otm):

| Path | Contents |
|------|----------|
| `src/otm/config/` | Environment and start-up data (`accounts-setup`): loading, validation and seeding the database. Seeding only inserts what is missing |
| `src/otm/importing/` | Importing a bank file (OFX, QFX or ANZ Excel) into one existing bank account; used by the web app and the command line |
| `src/otm/web/` | The Flask application: `app.py` (routes), `summary.py`, `templates/`, `static/` |
| `src/otm/cli.py`, `src/otm/__main__.py` | The command line: `python -m otm <command>` |
| `tests/` | Unit tests (`test_*.py`, run with `unittest`), the API integration tests (`test-api.ps1`) and the performance benchmarks (`benchmark.py`) |
| `power-bi/` | A Power BI project (`on-the-money.pbip`, see [Power BI report](#power-bi-report)) that reads the `dimension` and `fact` views |

For development, install it in editable mode (preferably in a virtual environment), then run the commands and tests from anywhere:

```powershell
pip install -e ".[import]"
python -m otm --help
python -m unittest discover -s tests
```

Commands: `import`, `apply-config` and `export-config` (each takes `-e <environment>`) and `serve`. `pip install` also provides a plain `otm` command. `deploy.ps1` does not need an install: it runs the code from `src\` and copies the package to the app folder.

## Setup

### Preferred database bootstrap

Use [deploy.ps1](deploy.ps1) as the single setup entry point. It applies the repository SQL in this order:

1. Database creation (if the database does not exist)
2. Schema creation
3. Table creation
4. Sequence creation
5. View creation
6. Function creation
7. Start-up data: the JSON files in the private folder's `accounts-setup\` (copied there from a configuration set by `init-environment.ps1`; applied by `python -m otm apply-config -e <environment>`: account types, general ledger entry types, import rule types, chart of accounts, system accounts, the dates calendar and a minimal set of import rules; no bank accounts). There is no such data in `sql/`. The default configuration set is `template/config-sets/default-data`. Each set is complete on its own and you choose one when you initialise the environment: development and test environments can start from the `test-data` set instead (sample bank accounts with opening balances, richer import rules, sample bank files and its own types and chart of accounts) with `-ConfigSet test-data` on `init-environment.ps1`; the environment name says which kind it is. Whatever the set, the private folder gets the same layout. More sets, such as one per country, can be added under `template/config-sets/`. This is initial data: it only adds what is missing and never changes data that already exists, so re-deploying does not overwrite anything (see [environments/README.md](environments/README.md)). `python -m otm export-config -e <environment>` (or **Tools > Export configuration**) writes the configuration to a new zip of these files, to set up another environment
8. Private init scripts for the environment (other private data, kept outside the repo)

Each SQL folder is run in file-name order, so numeric prefixes control ordering.

Every deploy names an environment: `.\deploy.ps1 -Environment sample_environment`. The name selects two things:

- **Environment file** (local, git-ignored): `environments\*.json` with `name` (what you pass to `-Environment`; defaults to the file name) and `privatePath` (the private folder). Sub-folders are fine. To create one, follow [environments/README.md](environments/README.md).
- **Private folder** (outside the repo, at `privatePath`): holds `connection_strings.py` (the only place database host/port/name/user/password live; also used by the API, copied to `-AppPath`), `accounts-setup\*.json`, `init\*.sql`, bank exports and notes.

Parameters:

- `-Environment` **mandatory**; lowercase letters, digits and underscores (e.g. `sample_environment`)
- `-Target` `All` (default), `Python` or `Database`
- `-AppPath` default `C:\otm\src` (Python files only)
- `-SkipSetup` skips step 7 (the `accounts-setup\` JSON files, bank accounts included)
- `-SkipPrivateData` skips step 8 (`<privatePath>\init\*.sql`)

The password is requested once (or taken from `PGPASSWORD` if already set). Requires `psql` and PowerShell 7 on the PATH.

#### Private data (kept out of git and away from AI tools)

Run `.\init-environment.ps1 -Environment sample_environment` once to create `~\otm-private\sample_environment` (outside the repo) from a configuration set in the repository's [template/config-sets](template/config-sets) folder (`default-data` unless you pass `-ConfigSet`). It contains `connection_strings.py`, `accounts-setup\` (JSON initial data: account types, chart of accounts, rules; add your own `bank-accounts.json` with your bank accounts, ledger links and opening balances, or add the accounts in the app; see [environments/README.md](environments/README.md)), `init\` (any other psql scripts) and `notes\` (personal markdown). The `test-data` set also fills `sample-bank-files\` with sample bank files. Add `-ConfigSet test-data` for a development or test environment (sample accounts and bank files). Then import bank files from the app (**Banking > Import bank files**) or with `python -m otm import`; keep the files wherever you like. Never add this folder to the VS Code workspace.

Example:

```powershell
./deploy.ps1 -Environment sample_environment -Target Database
```

### Manual setup scope

If you do not use the init script, make sure you apply the SQL under these folders in dependency order:

1. `sql/database/`
2. `sql/schema/`
3. `sql/tables/`
4. `sql/sequence/`
5. `sql/views/`
6. `sql/functions/`

Start-up data is not SQL: it is the JSON files of a configuration set under `template/config-sets/` (`default-data`, `test-data`, ...), copied by `init-environment.ps1` to the environment's private `accounts-setup\` folder and applied by `python -m otm apply-config` after these folders.

`sql/migrations/` holds one-off upgrade scripts for existing databases. They are not part of a new setup and are not run by `deploy.ps1`; each one documents when and how to run it.

### Database Reset for Testing

To reset the test database by dropping all objects and starting fresh:

```powershell
./drop-scripts/otm-drop-all-db-objects.ps1
```

This script drops all database objects in the correct dependency order:
1. All views (via `drop-views.sql`)
2. All functions (via `drop-functions.sql`)
3. All sequences (via `drop-other-objects.sql`)
4. All tables and schemas (via `drop-tables-and-schema.sql`)

After dropping objects, you can re-initialize the database using the setup process described above.

### API configuration

If you plan to use the Flask API, `connection_strings.py` lives in the environment's private folder (`privatePath` in its environments JSON) and is copied next to the `otm` package by `deploy.ps1`; `init-environment.ps1` creates a template. It must define:

- `s_databasename`
- `s_username`
- `s_password`
- `s_host`
- `n_port`

## Usage

### Importing data

Bank files, OFX (`.ofx`, `.qfx`) and ANZ Excel (`.xls`, `.xlsx`, account or mortgage layout), are imported into an existing bank account in one of two ways. The format is worked out from the file itself.

- **The web app:** **Banking > Import bank files**: pick a bank account and any number of files, click **Preview** to see what would happen (nothing changes), then confirm. The files are imported in name order, each in its own transaction, and are not kept on disk (each is recorded in the database, see below).
- **The command line:** one file into one existing bank account per call: `python -m otm import`. To import several files, run it once per file. The file is read from where it is and left there. Connection details come from the environment (see [environments/README.md](environments/README.md)); you are prompted for the password if it isn't stored in `connection_strings.py`.

```bash
# Import one file into a bank account (bank.account description; case does not matter)
python -m otm import -e sample_environment -a "ANZ Current" -f C:\Downloads\statement.ofx
```

An import never silently replaces existing transactions. If a file contains transactions that are already imported, the whole file fails with a message naming a few of them, and nothing is imported. For OFX files, a transaction is already imported when its `FITID` matches, so overlapping statements that share a date but list different items import cleanly. For ANZ Excel files it is any existing transaction on a date in the file. To replace them on purpose, add `--overwrite` (the web page has a checkbox); this deletes the matching transactions, their ledger entries and any manual links or splits, then loads them again:

```bash
python -m otm import -e sample_environment -a "ANZ Current" -f statement.ofx --overwrite
```

An ANZ Excel file with any line that has no `Processed Date` (the bank has not finished with it), or no `Processed Date` column, is refused whole before the database is touched, so no transactions or ledger entries are made; the message names the sheet rows. The database also refuses such a file.

Every successful import is recorded permanently in `bank.import_file`: the file's original bytes (so nothing is lost whatever its format), its SHA-256, size, name, the bank account, how many transactions it added and their date range, whether it replaced duplicates, and when. The record is written in the same transaction as the transactions, so a refused or failed import leaves none, and it stays when a later import replaces the transactions. (The `load.*` staging tables are not an audit: each import empties them.) The **Import bank files** page lists the previous imports of the chosen account with a download link, and the command line lists them too:

```bash
python -m otm import-history -e sample_environment -a "ANZ Current" -n 10
```

**Importing the wrong file.** Three checks help before it happens, and one undoes it after:

- **Preview, then confirm.** On the web page, **Preview** runs the whole import and rolls it back, so nothing changes; the page shows, for each file, the format, the number of transactions, the date range, the oldest and newest lines, and for an OFX file the account id the file carries beside the bank account's own external identifier (a bank may mask it, so compare by eye). Only then does **Looks right: import** appear. On the command line, add `--preview` to `import`. A file that would be refused (for example as a duplicate) shows its refusal in the preview. Files are previewed in one transaction in name order, so a later file sees the effect of the earlier ones.
- **Same file warning.** Because each import keeps the file's SHA-256, the preview (and the command line) warns when the exact same file was already imported (not voided), into any account.
- **Void.** `python -m otm void-import -e sample_environment --id <id> --reason "Imported into the wrong account"` (the id is in `import-history`; `--preview` shows what would be deleted first), or **Void** in the page's *Previous imports*. It deletes the transactions that import added and their ledger entries, with any splits, transfer links and links you made by hand on them (the preview counts them), refreshes the monthly summary, and marks the record voided with your reason and the time. The record and the file stay, so the evidence of what was loaded and undone remains, and the file can be imported again. A voided import is not counted by the same-file warning. Transactions a later `--overwrite` import replaced belong to that later import and are not touched.

The ledger entries are deleted rather than reversed on purpose. They are generated from the bank file (the import rules repost them whenever they run), not a separate business event, and the app has no closed periods or filed returns that a deletion could falsify. A reversal would also leave the voided transactions in `bank.transaction`, for every balance, running balance, rule, search and view to skip. If the app ever locks periods, voiding would need to become a reversal.

### API

The Flask application is [src/otm/web/app.py](src/otm/web/app.py); `python -m otm serve` runs it.

#### Which environment the API uses

The API connects to the database defined in the `connection_strings.py` that sits next to the `otm` package. That file is git-ignored, so it is not in the repo; `deploy.ps1` copies it from the chosen environment's private folder into `-AppPath` (default `C:\otm\src`) together with the package. The deployment also records the selected environment name, which appears beneath **On The Money** in the navigation bar. For a manually configured run, set `OTM_ENVIRONMENT_NAME` in the terminal if you want to show a label. Deploy the app, then run it from that folder:

```powershell
.\deploy.ps1 -Environment sample_environment -Target Python
cd C:\otm\src
python -m otm serve
```

`serve` refuses to start, with a message, if something is already listening on `127.0.0.1:5000` (for example the server still running in another terminal), so requests never reach an old server. The environment is whichever one you last deployed to that `-AppPath`. To switch environments, deploy again with the other `-Environment`. Running `python -m otm serve` from the repo fails on the `connection_strings` import unless you have placed a `connection_strings.py` in the folder you run it from.

#### Starting the API
Set a password and a signing key in the terminal that launches the API (do not put them in the repository). In PowerShell:

```powershell
$env:OTM_API_PASSWORD = Read-Host "API password" -AsSecureString | ConvertFrom-SecureString -AsPlainText
$env:OTM_API_SECRET_KEY = python -c "import secrets; print(secrets.token_urlsafe(48))"
cd C:\otm\src
python -m otm serve
```

Visit `http://127.0.0.1:5000/login` and sign in. The API only listens on loopback; the debugger is disabled. Browser pages and API calls require a login session, and requests that change data require the CSRF token supplied by the pages. A generated signing key is valid for this run; keep a stable, private key in your host's secret store if sessions must survive restarts. Changing the password does not invalidate existing sessions: rotate the signing key as well to sign them out.

For future hosting, run the app with a production WSGI server behind an authenticated/TLS reverse proxy, set `OTM_API_SECURE_COOKIE=true`, keep the signing key and password in the host's secret store, and rate-limit `/login` at the proxy. Do not expose the Flask development server or HTTP port to the network. The current single-password login grants both read and write access; separate users/roles would require further changes.

Current routes include:

- `GET /login`, `POST /login`, `POST /logout`
- Pages: `GET /` (summary: net worth as at today, total assets against total debt and the largest asset accounts, read from `/accounts/books/balances`, plus the data-as-at date), `GET /reports/bank-accounts-summary` (**Banking > Bank accounts summary**: every bank account with its balance, read from `/accounts/bank/balances`), `GET /bank-accounts` (**Setup > Bank accounts**: add or edit bank accounts), `GET /reports/balance-sheet` (the **Accounting > Reports** menu: assets, liabilities and equity at the end of a chosen year and month, read from `/accounts/books/balances` with the months offered by `/accounts/books/date-range`; `?period=YYYY-MM` selects the month; each account links to its ledger entries and back to the report at the same month), `GET /reports/net-worth` (asset accounts less liability accounts at the end of a chosen month, same data and `?period=` as the balance sheet), `GET /reports/profit-and-loss` (income less expenses over a month, January to the month, or a whole year: `?period=YYYY-MM&span=month|ytd|year`, read from `/accounts/books/balances` with `from` and `to`; the uncategorised accounts are listed separately outside the profit, money in and money out each linked to its entries; the ledger back link keeps `period` and `span`), `GET /reports/net-worth-trend` (an area chart and table of the net worth at the end of each of the 12 months up to the chosen `?period=YYYY-MM`, read from `/accounts/books/net-worth-by-month`; the chart is drawn by `static/js/charts.js`); reports are listed in [reports.py](src/otm/web/reports.py), so a new report adds an entry there plus its route and template, and uses the shared `static/js/reports.js` and `_report_period.html` (and `_report_span.html` for a report over a span of time), `GET /journal-entries` (**Accounting > Journal entries**: post and delete manual journal entries), `GET /bank-accounts/<id>` (account transaction history), `GET /rules`, `GET /rules/new` (**Banking > Rules > Add rule**: one page for every kind of rule, with *Rule Type* choosing expense, income, asset purchase, transfer in or transfer out; `?kind=` starts it on one of them)
- `PUT /summary/populate`
- Importing bank files (**Banking > Import bank files**): `GET /import-bank-files` (page; lists the accounts from `/accounts/bank/balances?include_closed=true`) and `POST /accounts/bank/<id>/import` (multipart form: one or more `files`, and `overwrite=true` to replace transactions a file duplicates; the format of each OFX/QFX or ANZ Excel file is worked out from the file and must be linked to the account's bank and account type in **Setup > Bank file formats** (JSON is refused as not supported yet); files are imported in name order, each in its own transaction, by the same code as `python -m otm import`, with the import rules, ledger and monthly summary updated as for any import, and nothing kept on disk; the upload is limited to 50 MB; returns `{message, imported, failed, skipped, results: [{file_name, status, message, file_format, transaction_count, first_date, last_date}]}`: a file that is refused, for example because it duplicates transactions already imported, is `failed` in `results` (not an HTTP error) and the files after it are `skipped`, while those before it stay imported; 400 when no file is sent, 404 for an unknown bank account, 413 when the upload is too large). With the form field `preview=true` the files go through the real import in one transaction that is rolled back, so nothing changes, and the results have status `previewed` plus `file_account_id` (the account id an OFX file carries), `account_external_id` (the bank account's own), `first_lines`/`last_lines` (`{date, amount, description}`, the oldest and newest transactions) and `same_file_imports` (earlier, not voided imports of the same file, by SHA-256); the response also has `preview` and `previewed`. `POST /accounts/bank/imports/<import_file_id>/void` (JSON body `{"reason": "...", "preview": true}`; through `bank.void_bank_import`: deletes the transactions that import added and their ledger entries, with their splits, transfer links and manual links, refreshes the monthly summary and marks the record voided; the record and file stay; returns `{message, preview, transactions, gl_rows, splits, manual_links, transfer_links}`; `preview` only reports the counts; 400 for a missing reason, a non-object body or an import already voided, 404 for an unknown import). `GET /accounts/bank/<id>/imports?limit=` (the recorded imports of a bank account, newest first, 1 to 500, default 50: `{import_file_id, bank_account_id, bank_account, file_name, file_format, file_size, file_sha256, transaction_count, first_date, last_date, was_overwrite, imported_at, voided_at, void_reason}`, without the file content; 400 for a bad limit, 404 for an unknown account) and `GET /accounts/bank/imports/<import_file_id>/file` (the file exactly as imported, as an attachment; 404 for an unknown record) read the permanent record in `bank.import_file`.
- `POST /rules/expense`, `POST /rules/income` and `POST /rules/asset-purchase` (take the same fields, with `s_expense_account`, `s_income_account` or `s_purchased_asset_account`; used by the **Add rule** page and by the **+ Rule** link at the end of each row on the account transaction page, which makes an income rule for a deposit and, for a withdrawal, an expense rule or (chosen in the dialog) an asset purchase rule, pre-fills the match fields from that transaction (as editable patterns that start as a literal match: `%` and `_` in the transaction's own text are escaped, and `%` typed by hand is a wildcard), restricts the rule to that bank account and uses its ledger account as the cash account). A rule matches the description either by `s_wildcard_field` (one pattern tested against the transaction's combined description) or by the individual fields `s_details`, `s_particulars`, `s_code`, `s_reference`, `s_ofx_name` and `s_ofx_memo`, not both (a request with both is refused); `s_bank_account`, `s_type` and `b_is_deposit` narrow either kind (`s_bank_account` and `s_bank_account_type`, cash, credit or debt, are alternatives). `s_cash_account` is optional: blank means any, the ledger account of the transaction's own bank account. An asset purchase rule debits the asset account (for example Shares) and credits the cash account, so the money stays on the balance sheet instead of becoming an expense; it only matches withdrawals, so `b_is_deposit` is ignored. `POST /rules/transfer-in` and `POST /rules/transfer-out` (same fields, with `s_cash_in_transit_account` optional: when blank, the Cash in Transit account chosen in **Setup > System accounts** is used; used by the **Add rule** page and the **+ Rule** dialog's *Rule type*) make `bank.save_import_rule` rules of type `inter-account-transfer-in` (deposits: Dr cash account, Cr Cash in Transit) and `inter-account-transfer-out` (withdrawals: Dr Cash in Transit, Cr cash account), so both sides of a transfer between your own accounts post through Cash in Transit; `b_is_deposit` is ignored. The cash account of any rule type can be a liability such as a mortgage. `DELETE /rules/<id>` (used by the **Delete** button on **View rules**) refuses with 409 a rule that bank transactions still use; the page then asks, and resends with the body `{"existing_transactions": "rules"}` (the remaining rules decide those transactions again) or `{"existing_transactions": "account", "account_id": n}` (link each by hand to that account, with the account rules of `PUT .../account`), through `bank.delete_import_rule`. Transactions already linked or split by hand keep their account, and nothing changes if any transaction cannot be handled.
- `GET /rules/suggestions` (the **Suggested rules** page), `GET /rules/suggestions/list` (optional `min_support`, `limit`: wildcard rules that bank.suggest_import_rules derives from transactions linked by hand that no rule explains and that would make no false match, each with its account, kind, scope, support and the uncategorised transactions it would also match), `POST /rules/suggestions/accept` (body `pattern`, `kind`, `account`, `scope` of account, type or all, `bank_account` or `bank_account_type`, optional `run_rules`: makes a priority -100 wildcard rule with no cash account, unless an identical one exists) and `POST /rules/suggestions/reject` (body `pattern`, `account`: remembered in bank.rejected_rule_suggestion so it is not suggested again).
- `POST /rules/apply` (optional body `{"bank_account_id": n}`: runs the import rules again over imported transactions and reposts the ledger entries that need it, meaning those whose matched rule changed, that have no entry, or whose rule was edited after the entry was written, so running it again with nothing changed reposts nothing; `count` is the number of entries reposted; accounts linked or split by hand are always kept, so reset one from the bank transactions page first if the rules should decide it). Used by the **Run rules** item in the **Banking > Rules** menu.
- `PUT /rules/<id>` (body as for the `POST /rules/<kind>` of the rule's type; replaces the rule's priority, matching fields and accounts through `bank.save_import_rule`, keeping its type and dates unless `d_start_date`/`d_end_date` are given; 400 for a bad body, an unknown account or a rule that cannot be edited (a retired type, or one posting to more than one debit and credit account), 404 for an unknown rule; imported transactions keep their entries until `POST /rules/apply`) and `GET /rules/<id>/edit` (the add-rule page of the rule's type, filled in; the **Edit** button on **View rules**).
- Configuration export (**Tools > Export configuration**): `GET /export-configuration` (page) and `GET /config/export` (a zip, `on-the-money-config-<date>.zip`, of the `accounts-setup` JSON files built from the database: account types, banks and bank file formats, import rule types, chart of accounts, system accounts, bank accounts with their opening balances, the dates calendar and import rules; no bank transactions). Unzip it into another environment's private folder and deploy.
- `GET /accounts/bank`
- `GET /transaction-search` (**Tools > Search**) and `GET /accounts/bank/transactions/search?q=&amount_min=&amount_max=&from=&to=&bank_account_id=&limit=&offset=` (finds bank transactions across all bank accounts, or one, newest first by processed date (transaction date when not processed) and then the bank's order, through `bank.search_bank_transactions`: every word of `q` must appear, ignoring case, in the details, particulars, code, reference, OFX name, OFX memo or other party account number; `amount_min`/`amount_max` compare the size of the amount, so withdrawals and deposits both match, and the same value for both is an exact amount; `from`/`to` are `YYYY-MM-DD` and limit the processed date; at least one of `q`, `amount_min` and `amount_max` is required, else 400; `limit` is 1 to 500, default 100; every row carries `total_count`, the number of matches before paging). The page links each result to `/bank-accounts/<id>?month=YYYY-MM#tx-<id>`.
- `GET /accounts/bank/transactions/<id>/transfer-link-candidates`, `PUT` and `DELETE /accounts/bank/transactions/<id>/transfer-link` (body of the PUT `{"linked_transaction_id": n}`) and `POST /accounts/bank/transactions/transfer-links/auto` (tie together the two sides of a transfer between your own bank accounts in `bank.transfer_link`: a different bank account, the same amount with the opposite sign, dated within 3 days, either at least one of the two already posted to the Cash in Transit system account or both posted to `uncategorised debit`/`uncategorised credit`, and neither already linked, else 400 (also 400 while no Cash in Transit account is chosen); linking also posts a side that is uncategorised to Cash in Transit as a manual link (`books.set_bank_transaction_account`), and leaves a side posted to any other account as it is; removing the link leaves the accounts as they are; the candidates are listed closest date first; the PUT returns `{message, posted_count}`; the auto route links only pairs that are each other's single match, same-day matches first, and returns `{message, count, posted_count}`: pairs linked and transactions moved to Cash in Transit). `GET /accounts/bank/<id>/transactions` returns `transfer_link` (null, or the other transaction's `transaction_id`, `bank_account_id`, `bank_account`, `transaction_date`, `processed_date`, `amount` and `is_automatic`). Used from the transaction window (click a row or its Tx number on the bank account page) and **Banking > Link matching transfers**.
- `GET /accounts/bank/data-as-at`
- `GET /accounts/bank/<id>/transactions?limit=&offset=&month=` (`month=YYYY-MM` returns just that month, up to 1000 rows by default; a transaction is in the month it was **processed** in, its transaction date's month when it has no processed date), `GET /accounts/bank/<id>/transaction-months` (months that have transactions, newest first). Rows are in the bank's order: processed date, then the line's place in its import file (`bank.transaction.file_sequence`, 1 = the oldest line of the file whichever way the bank listed it; ANZ lists newest first, which the import detects from the file's balances, else its dates), then the transaction date and id for rows imported before the sequence existed. `running_balance` is the account's opening balance (its ledger entries that are not bank transactions) plus the amounts in that order, deliberately not using the ledger's dates or entries for the transactions; `balance_variance` is the bank's balance minus it. The account transaction page shows one month at a time, with a month picker and Older/Newer buttons. Its columns are Date (processed date, with the transaction date underneath when different), Tx (the bank transaction id), Amount, Account, Description (every filled bank field joined together, with a tooltip naming each), Balance and Rule, so most of it fits an HD screen without scrolling; columns can be dragged wider, and the table scrolls inside the window so its horizontal scroll bar stays at the bottom of the screen. A link such as `/bank-accounts/<id>?month=YYYY-MM#tx-<transaction id>` opens that month (by processed date) with the transaction highlighted; the **Bank Tx** column of an account's ledger entries links this way.
- `PUT /accounts/bank/transactions/<id>/account` (body `{"account_id": n}`: links a bank transaction to a revenue account for a deposit or an expense account for a withdrawal (an expense account also takes a deposit, which reduces the expense, for example a friend paying back their share), or to any asset or liability account for either (Cash in Transit for a transfer between your own bank accounts, an asset such as Shares for buying or selling it, or a loan such as the mortgage for paying it down or drawing it down), and reposts its ledger entry; the bank account's own ledger account is refused; import rules keep the link afterwards), `PUT /accounts/bank/transactions/<id>/split` (body `{"lines": [{"account_id": n, "amount": x}, {"account_id": m, "amount": y}]}`: splits the transaction between two different accounts, each following the same account rules, with positive amounts that add up to the transaction amount, e.g. a 3,000.00 payment as 800.00 to the Mortgage liability and 2,200.00 to Mortgage Interest; stored in `bank.transaction_split`, kept by import rules and replacing a single link), `DELETE /accounts/bank/transactions/<id>/account` (removes the link or split so the import rules decide again). `GET /accounts/bank/<id>/transactions` returns `splits` (null, or the two lines). These are used from the **Account** column of the account transaction page: click an account name to pick another one, or choose **Split between two accounts...**.
- Journal entries (**Accounting > Journal entries**): `GET /journal-entries/list?limit=&offset=` (manual entries, GL type 1, newest first, each with its lines; limit 1 to 200), `POST /journal-entries` (body `{"gl_date": "YYYY-MM-DD", "memo": "...", "debits": [{"account_id": n, "amount": x}], "credits": [...]}` with one or two lines per side that add up to the same total; it posts through `books.insert_journal_entry_basic`), `DELETE /journal-entries/<gl_grouping_id>` (manual entries only; bank and system entries are refused). Use it for entries that have no bank transaction, such as revaluing shares or property against `Revaluation Surplus`. Run the monthly population afterwards to refresh the summary reports.
- Help (the **Help** menu): `GET /help` (index) and `GET /help/<slug>` for each topic in [help_topics.py](src/otm/web/help_topics.py) (`getting-started`, `bank-transactions`, `import-rules`, `assets`, `journal-entries`, `house-and-mortgage`, `mortgage-transfer`, `chart-and-balance-sheet`, `net-worth`, `net-worth-trend`, `profit-and-loss`, `setup-and-tools`), rendered from `src/otm/web/templates/help/<slug>.html`. Help is static pages of short worked examples with no JSON endpoint; update the matching topic whenever a change alters what it describes.
- `GET /accounts/books[?account_type=asset]` (account lookup for drop-downs: `{account_id, account_code, description, account_type}`, grouped by type in the order asset, liability, equity, revenue, expense, then by description within each type), `GET /accounts/books/chart` (chart of accounts with balances; used by the **Setup > Chart of accounts** and **Journal entries** pages), `GET /accounts/books/balances?to=YYYY-MM-DD[&from=YYYY-MM-DD]` (each account's debits minus credits up to `to`, or between `from` and `to`; used by the reports; 400 for a missing or malformed date or `from` after `to`), `GET /accounts/books/date-range` (first and last ledger dates, null when empty; used by the report year and month selectors), `GET /accounts/books/net-worth-by-month?to=YYYY-MM-DD[&months=12][&exclude_revaluations=true]` (assets, liabilities and net worth at the end of each of the last `months` months up to the month of `to`, oldest first, from `books.get_net_worth_by_month`; `exclude_revaluations=true` leaves out revaluations, the journal entries with a line on Revaluation Surplus, and is off by default; months before the first ledger entry are left out; 400 for a missing or malformed `to` or `months` outside 1 to 120), `GET /accounts/books/<id>/transactions` (ledger entries with running balance, the source bank transaction's id, bank account and date)
- System accounts (**Setup > System accounts**): `GET /system-accounts` (page), `GET /accounts/books/system-accounts` (each role with the account chosen for it: `{role, title, description, account_type, account_id, account_code, account_description}`; today the only role is `cash_in_transit`) and `PUT /accounts/books/system-accounts/<role>` (body `{"account_id": n}`; through `books.set_system_account`; `cash_in_transit` must be an asset account that is not a bank account's own ledger account, else 400; unknown role or account, 404). The choice is stored in `books.system_account` (seeded at deploy from the account named `Cash in Transit`). The transfer rule functions, the `fact.inter_account_transfers` view and the transfer link rule use it instead of the account's description, and the chosen account is protected like the built-in ones.
- Chart of accounts accounts (under the **Setup** menu): `GET /chart-of-accounts` (list), `GET /chart-of-accounts/new` and `GET /chart-of-accounts/<id>/edit` (pages), `GET /accounts/books/<id>`, `POST /accounts/books`, `PUT /accounts/books/<id>`, `DELETE /accounts/books/<id>`
- Bank accounts: `GET /bank-accounts` (the **Setup > Bank accounts** page; lists accounts using `/accounts/bank/balances?include_closed=true`, which also returns `ledger_account_id`/`ledger_account_code`/`ledger_account`, the account's default ledger account shown as a link, with links to edit), `GET /bank-accounts/new` and `GET /bank-accounts/<id>/edit` (pages; the edit page shows the ledger account as a link), `GET /accounts/bank/<id>` (also returns the ledger account's `ledger_account_code` and `ledger_account`), `POST /accounts/bank` (also creates the ledger account, link and opening balance; requires `bank`, the name of a bank from `/lookups/banks/list`), `PUT /accounts/bank/<id>` (bank accounts are closed with a close date, not deleted)
- Lookup tables (`gl-types`, `ledger-account-types`, `bank-account-types`, `import-rule-types`, `banks`), under the **Setup** menu: `GET /lookups/<slug>` (page), `GET /lookups/<slug>/list`, `POST /lookups/<slug>`, `PUT /lookups/<slug>/<id>`, `DELETE /lookups/<slug>/<id>`
- Bank file formats (**Setup > Bank file formats**): which file formats each bank has for each kind of bank account (`bank.bank_file_format`; the import refuses a file whose format is not linked for the account's bank and account type, and JSON is not supported yet). `GET /bank-file-formats` (page), `GET /bank-file-formats/list` (`{links, banks, account_types, file_formats}`), `POST /bank-file-formats` (body `{bank_id, bank_account_type_id, file_format}`; 400 invalid, 404 unknown bank or type, 409 already linked) and `DELETE /bank-file-formats/<bank_id>/<bank_account_type_id>/<file_format>` (404 when not linked)

#### Look and feel

All pages extend [base.html](src/otm/web/templates/base.html), which holds the navigation menu and loads the shared styles and script. Styling lives in [src/otm/web/static/css/](src/otm/web/static/css):

- `theme.css` — design tokens (colours, fonts, spacing) as CSS variables. Change the look of the whole site here.
- `app.css` — layout and components (navbar, buttons, tables, forms, alerts) built only from those tokens.

Pages should reuse these classes and not add inline styles or hard-coded colours. Shared browser helpers (CSRF headers, fetch, logout, monthly population) are in `src/otm/web/static/js/app.js`. New menu entries go in `base.html`.

## Testing

Unit tests (no database needed): `python -m unittest discover -s tests`.

Canonical API integration tests are in [tests/test-api.ps1](tests/test-api.ps1).

Run them after starting the API; use the same password when prompted (or set `OTM_API_PASSWORD` in the test terminal). Tests operate on your configured database and can create rules or recalculate summaries:

```powershell
./tests/test-api.ps1
```

### Performance benchmarks

The app is meant to run on old, modest hardware (a NAS or an old laptop with 4 GB of RAM or less), so what a person waits for has budgets: the **front page summary within 2 seconds**, each **report within 5 seconds** and each **tool within 10 seconds**. [tests/benchmark.py](tests/benchmark.py) checks them: it creates a throwaway database, loads 50,000 bank transactions (five years at 10,000 a year) with their ledger entries, rules and transfers, runs the real application against it and times the front page, every report and data page, and every tool (add a rule and run the rules, run monthly population, link matching transfers, export configuration, import a 1,000-line file and void it). The exit code is 1 when anything is over its budget.

```powershell
$env:PGUSER = "postgres"; $env:PGPASSWORD = "<password>"   # PGHOST and PGPORT too if not local
python tests/benchmark.py                          # 50,000 transactions, three runs of each report
python tests/benchmark.py --transactions 10000 --runs 1   # a quick check
python tests/benchmark.py --budget-factor 0.25     # demand 4x headroom, for a machine faster than the target
```

It needs PostgreSQL and `psql` on the PATH and takes a few minutes, so it is not part of the unit tests; run it when a change may affect performance. It only creates and drops the database named by `--database` (default `otm_benchmark`; the name must contain "benchmark") and never uses an environment or a private folder. A new tool, report or data page gets a benchmark in the same file.

## Power BI report

[power-bi/on-the-money.pbip](power-bi/on-the-money.pbip) is the **on the money** Power BI Desktop project (the PBIP format, so the report and model are plain files that diff in git). It imports the `dimension.*` and `fact.*` views of your database; it never reads the private folders.

- Open the `.pbip` in Power BI Desktop, then **Home > Transform data > Edit parameters** and set `Server` (the host, with `:port` if it is not the default) and `Database` (your database name) for your environment, and **Refresh**. Sign in with the PostgreSQL user from your environment's `connection_strings.py`.
- **Do not commit your server and database.** Desktop saves the parameter values into `model.bim`; before committing set `Server` back to `localhost` and `Database` to `onthemoney` (or discard that change with `git restore`). `tests/test_power_bi.py` fails if a placeholder was changed or an IP address is in a Power BI file.
- Run **Run monthly population** (the menu button, `PUT /summary/populate`) first, so the monthly summary tables behind `fact.account_balance` and `fact.account_movement` are current.
- On the Front Page, Income includes all revenue accounts, Assets and Liabilities use general-ledger balances only, and Bank Accounts shows balances grouped by cash, credit, and debt.
- **The report must stay compatible with the code at all times.** The model must only use views that exist in `sql/views/`, with columns those views return. When a view or column is added, renamed or dropped, update the model and visuals in the same change; `tests/test_power_bi.py` checks it without a database. See `.github/instructions/power-bi.instructions.md`. The Power BI table `fact bank_transfers` reads `fact.inter_account_transfers` (renamed in the database but kept in the report so visuals keep working). The `fact cash_balance` table is computed in Power Query by summing `fact.bank_account_balance` for each month, so it is the net balance of all bank accounts (cards and loans count as negative).
- Relationships to `fact gl_entries` are many-to-one, so a transfer that has more than two ledger lines (the same `gl_id` repeated) does not break a refresh.
- `.pbi/localSettings.json`, `.pbi/cache.abf` and `.pbi/unappliedChanges.json` are git-ignored: they hold local state (including the cached data).

## Project Status

The project is pre-alpha.
Developed using Visual Studio Code and DBeaver on macOS 10.13 / Win 10 using Python 3.6.5 with PostgreSQL 10.4.

## Future Plans

- **API**: Expand the Flask API to cover more of the import and reporting workflow.
- **UI**: Potential development of a frontend.
