# Environments

An environment is a named deploy target (for example `sample_environment`). Every `deploy.ps1` run needs one: `.\deploy.ps1 -Environment <name>`.

Two places hold an environment's configuration, each with a single job:

| What | Where | In git? |
|------|-------|---------|
| Pointer: environment `name` and `privatePath` | `environments\*.json` (this folder; sub-folders allowed; file name is free) | **No** - `environments/*.json` is git-ignored |
| Everything private: connection details (`connection_strings.py`), `bank-accounts.json`, init SQL, bank exports, notes | the folder at `privatePath`, outside the repo | **No** |

Connection details (database, host, port, user, password) exist only in `connection_strings.py`, which is also the file the Flask API imports. Only this README and [environment.json.example](environment.json.example) are tracked.

## Environment file fields

- `name`: what you pass to `-Environment`. Lowercase letters, digits, underscores, starting with a letter. Optional; defaults to the file name without `.json`. Must be unique across all files.
- `privatePath`: the private folder. `~` and `%ENV_VARS%` are expanded. Must be outside the repo.

Bank accounts are not configured here: they live in `bank-accounts.json` in the private folder (see below). A `bankAccounts` entry left in an environment file is rejected with a message pointing here.

## Create a new environment

1. Copy the pointer template and edit it:

   ```powershell
   Copy-Item environments\environment.json.example environments\my_env.json
   ```

2. Scaffold the private folder from the repository's [template](../template) folder (never overwrites existing files):

   ```powershell
   .\init-environment.ps1 -Environment my_env -Database otm_my_env
   ```

   Optional `-DbHost`, `-DbPort`, `-DbUser`. Every file in `template\` is copied to `privatePath` (a `.template` suffix is dropped; `{{ENVIRONMENT}}`, `{{DATABASE}}`, `{{DB_HOST}}`, `{{DB_PORT}}` and `{{DB_USER}}` are filled in), plus the folders `init\`, `bank-exports\`, `notes\` and each account's incoming folder. To change what every new environment starts with, edit `template\`.

3. Edit `connection_strings.py` in the private folder. Set `s_password`, or leave `CHANGE_ME` to be prompted once on deploy.
   Edit `bank-accounts.json` with your accounts (format below). `deploy.ps1` applies it.

4. Deploy (creates the database if missing):

   ```powershell
   .\deploy.ps1 -Environment my_env
   ```

   Deploy runs the SQL folders and the private `default-data\*.json` (existing environments created before `default-data\` existed need `init-environment.ps1` run once to copy it), then applies `bank-accounts.json`, then runs `init\*.sql` from the private folder, copies `connection_strings.py` next to the `otm` package in `-AppPath`, and copies the `environments\*.json` pointers to `<AppPath>\environments` so the `otm` command can resolve `-e`.

## Bank accounts and ledger links (`bank-accounts.json`)

`<privatePath>\bank-accounts.json` declares your bank accounts, the chart-of-accounts (general ledger) account each one posts to, and the folder where its bank files are dropped for import. It holds account details, so it stays in the private folder; the code that applies it is in the repo. `init-environment.ps1` creates a starter file (fictional "Tractor Bank" accounts) from `template\`, and `deploy.ps1` applies it after the default data and before `init\*.sql`. You can also run it alone:

```powershell
python -m otm apply-bank-accounts -e my_env                  # apply
python -m otm apply-bank-accounts -e my_env --validate-only  # check the file only (no database)
```

```json
{
  "bankAccounts": [
    {
      "description": "My Current Account",
      "type": "cash",
      "openDate": "2020-01-01",
      "closeDate": "2099-12-31",
      "externalFriendlyName": null,
      "externalUniqueIdentifier": null,
      "ledgerAccount": { "accountCode": "10101", "description": "My Current Account" },
      "incomingFolder": "bank-exports\\current"
    },
    {
      "description": "My Mortgage",
      "type": "debt",
      "openDate": "2020-01-01",
      "ledgerAccount": { "accountCode": "20101" },
      "incomingFolder": "bank-exports\\mortgage",
      "format": "anz_mortgage_excel"
    }
  ]
}
```

Bank account fields:

- `description` (required, max 50): unique name; this is the key used to find the account again, and what `otm import -a` matches
- `type` (required): `cash`, `debt` or `credit`
- `openDate` (required) and `closeDate` (default `2099-12-31`): `YYYY-MM-DD`
- `externalFriendlyName`, `externalUniqueIdentifier` (optional): the bank's name/identifier for the account; each must be unique
- `ledgerAccount` (required):
  - `accountCode` (required, max 10 characters): the key used to find the ledger account again
  - `description` (optional, max 50): defaults to the bank account description; must be unique
  - `accountType` (optional): `asset` or `liability`. Default: `asset` for `cash`, `liability` for `debt` and `credit`
  - `openDate`, `closeDate` (optional): default to the bank account's dates
- `incomingFolder` (optional): folder, relative to `privatePath`, where new bank files for `python -m otm import` are copied; `init-environment.ps1` creates it. Accounts without one are not imported
- `format` (optional): `ofx`, `anz_excel` or `anz_mortgage_excel`. Default is inferred from the file extension (`.ofx`/`.qfx` is OFX, `.xls`/`.xlsx` is `anz_excel`); set `anz_mortgage_excel` for mortgage accounts

Applying is repeatable and never deletes anything. Existing bank accounts (matched by `description`) and ledger accounts (matched by `accountCode`) are updated to match the file, and missing ones are created and linked. Renaming a `description` therefore creates a new account; rename it in the database first. Removing an entry from the file does not remove it from the database.

## Default data (`default-data\*.json`)

`init-environment.ps1` copies `template\default-data\` into `<privatePath>\default-data\`, and `deploy.ps1` applies it (step 6, before `sql/default-data/`; skipped by `-SkipDefaultData`). Run it alone with `python -m otm apply-default-data -e my_env` (add `--validate-only` to check the files without a database). The files are not sensitive; they sit in the private folder so each environment can have its own.

| File | Table | Entry fields |
|------|-------|--------------|
| `bank-account-types.json` (`bankAccountTypes`) | `bank.account_type` | `id`, `name`, `description` |
| `debt-types.json` (`debtTypes`) | `bank.debt_type` | `id`, `name`, `description` |
| `ledger-account-types.json` (`ledgerAccountTypes`) | `books.account_type` | `id`, `name`, `description` |
| `chart-of-accounts.json` (`accounts`) | `books.account` | `code`, `type` (a ledger account type name), `description`, `openDate`, optional `closeDate` (default `2099-12-31`), optional `id` (only for account 0, which code refers to by primary key) |

Names and descriptions are at most 50 characters; `id` and `code` values must be unique. Applying only adds what is missing: existing rows (matched on id, name, description or code) are never changed or removed, so editing a description in the file does not rename it in the database. Keep the shipped ids and names: stored functions and the import rules refer to them (for example the `Cash`, `Other Income`, `Other Expense` and `Bank Charges` accounts used by `sql/default-data/07_bank.import_rule.sql`). Add your own accounts below the defaults.

The import rule types, `dimension.dates` and the default import rules are still SQL in `sql/default-data/`.

## Importing bank files

Copy files into an account's incoming folder, then run:

```powershell
python -m otm import -e my_env                          # all accounts
python -m otm import -e my_env -a "My Current Account"  # one account
python -m otm import -e my_env -f statement.ofx         # one specific file (re-import)
```

Each imported file is moved to a `processed` sub-folder of its incoming folder. Connection details come only from the environment; there are no `-db`/`-u`/`-p` flags.

## Keeping this up to date

Any change to the environment file fields, `otm-environment.ps1`, `init-environment.ps1`, `template\`, anything under `src/otm/config/`, `src/otm/importing/` or `src/otm/cli.py`, or the `deploy.ps1` parameters/private-data steps must update this file, `environment.json.example`, and the Setup section of the root README.
