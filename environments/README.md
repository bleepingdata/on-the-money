# Environments

An environment is a named deploy target (for example `sample_environment`). Every `deploy.ps1` run needs one: `.\deploy.ps1 -Environment <name>`.

Two places hold an environment's configuration, each with a single job:

| What | Where | In git? |
|------|-------|---------|
| Pointer: environment `name` and `privatePath` | `environments\*.json` (this folder; sub-folders allowed; file name is free) | **No** - `environments/*.json` is git-ignored |
| Everything private: connection details (`connection_strings.py`), start-up data (`accounts-setup\`, including your `accounts-setup\bank-accounts.json`), init SQL, bank exports, notes | the folder at `privatePath`, outside the repo | **No** |

Connection details (database, host, port, user, password) exist only in `connection_strings.py`, which is also the file the Flask API imports. Only this README and [environment.json.example](environment.json.example) are tracked.

## Environment file fields

- `name`: what you pass to `-Environment`. Lowercase letters, digits, underscores, starting with a letter. Optional; defaults to the file name without `.json`. Must be unique across all files.
- `privatePath`: the private folder. `~` and `%ENV_VARS%` are expanded. Must be outside the repo.

Bank accounts are not configured here: they are part of the environment's start-up data, `accounts-setup\bank-accounts.json` in the private folder (see below). A `bankAccounts` entry left in an environment file is rejected with a message pointing here.

## Create a new environment

1. Copy the pointer template and edit it:

   ```powershell
   Copy-Item environments\environment.json.example environments\my_env.json
   ```

2. Scaffold the private folder from the repository's [template](../template) folder (never overwrites existing files):

   ```powershell
   .\init-environment.ps1 -Environment my_env -Database otm_my_env
   ```

   Optional `-DbHost`, `-DbPort`, `-DbUser`, and `-ConfigSet <name>` to choose the start-up configuration set (a folder of `template\config-sets\`; default `default-data`; `test-data` for a development or test environment; see below). Every file of the chosen set is copied to `privatePath`, whatever the set is called (a `.template` suffix is dropped; a `.sample` suffix, used by the fictional bank files so they never match the ignore rules for real ones, is dropped and the file copied as it is; `{{ENVIRONMENT}}`, `{{DATABASE}}`, `{{DB_HOST}}`, `{{DB_PORT}}` and `{{DB_USER}}` are filled in), plus the folders `init\` and `notes\`. A set's own `sample-bank-files\` (sample bank files) is copied as it is. To change what new environments start with, edit the set under `template\config-sets\`.

3. Edit `connection_strings.py` in the private folder. Set `s_password`, or leave `CHANGE_ME` to be prompted once on deploy.
   With the default set, create `accounts-setup\bank-accounts.json` with your accounts (format below) **before the first deploy**: the start-up data is initial data and is only applied once. The `test-data` set already has sample accounts.

4. Deploy (creates the database if missing):

   ```powershell
   .\deploy.ps1 -Environment my_env
   ```

   Deploy runs the SQL folders and the private `accounts-setup\*.json` (existing environments created before `accounts-setup\` existed, or before a file was added to the template, need `init-environment.ps1` run once to copy the missing files; it never overwrites an existing one), then runs `init\*.sql` from the private folder, copies `connection_strings.py` next to the `otm` package in `-AppPath`, and copies the `environments\*.json` pointers to `<AppPath>\environments` so the `otm` command can resolve `-e`.

## Start-up configuration sets (`accounts-setup\*.json`)

An environment starts from one **configuration set**: a folder under `template\config-sets\` laid out like the private folder (`connection_strings.py.template`, `README.md`, `accounts-setup\` with the JSON files and, optionally, `sample-bank-files\`). `init-environment.ps1 -ConfigSet <name>` copies it to `privatePath`, so the private folder looks the same whichever set it came from and `deploy.ps1` and `apply-config` always read `<privatePath>\accounts-setup\` (there is no data in `sql/`). Each set is complete on its own (lookup types, chart of accounts, system accounts, dates calendar, import rules and, optionally, bank accounts); sets are alternatives, not layers. `default-data` is the default: a minimal set of import rules and no bank accounts, for you to add your own. Others are chosen with `-ConfigSet`, for example `test-data` below; more, such as one per country, can be added as further folders. The files are added when the environment is first deployed and **never used to change data afterwards**. Re-running a deploy inserts only what is missing: a row that already exists (matched on id, name, description, account code or, for a rule, what it matches) is skipped whole, never updated and never deleted. Editing a file after deployment therefore changes nothing in the database, except that a new entry is added.

Changing deployed data is not a deploy job. It is done in the application, not by editing these files: add and edit chart of accounts accounts (**Setup > Chart of accounts**), add and edit bank accounts (**Summary**, which also creates the ledger account, link and opening balance), and manage lookup types under **Setup** (`/lookups/<slug>`). Built-in rows and accounts (the shipped ones) cannot be deleted or renamed, because stored functions and the import code refer to them; a built-in lookup row's description and a built-in account's dates can still be changed.

`deploy.ps1` applies `<privatePath>\accounts-setup\` (step 6; skipped by `-SkipSetup`). Run it alone with `python -m otm apply-config -e my_env` (add `--validate-only` to check the files without a database). The lookup and chart files are not sensitive; `bank-accounts.json` and `rules.json` are, which is why the folder lives in the private path.

### The `test-data` set

For development and test environments, `template\config-sets\test-data\` is a complete set in the same file formats as `default-data`, with its own copies of every file (types, chart of accounts, system accounts, dates), richer rules, the fictional bank accounts and sample bank files in its `sample-bank-files\` subfolder. `init-environment.ps1 -ConfigSet test-data` copies it (never overwriting) and a normal `deploy.ps1` applies it; the sample files go to the private `sample-bank-files\`, one folder per account, named after it (`ANZ Credit Card` is in `anz-credit-card`; a convention for the samples only, there is no mapping: you choose the account when you import). Like any set it only adds what is missing. The test chart of accounts is its own file: it starts as a copy of the default chart, but the two may diverge. There is no flag marking an environment as a test environment: the environment name (and the set you choose) says which it is. A set is not exported by `export-config` (which reads the database), and has no page or endpoint in the application. The sample accounts are ANZ Current and ANZ Savings accounts, an ANZ Credit Card (credit), an ANZ Mortgage (debt, ANZ mortgage layout, opening balance 300,000.00 owed), an ANZ New Mortgage (debt, no opening balance: its file starts with the drawdown, and the bank lists the balance as the amount owed), a Kiwibank Mortgage, and ANZ Everyday Excel and ANZ Everyday OFX (the same three months of ANZ-style files, newest first, to check running balances against the bank's); import the sample OFX and Excel files into the matching account to try an import. The January 2025 current, savings, card and mortgage files hold transfers for **Banking > Link matching transfers** to link and some it must leave (see the set's `README.md`).

**Moving a configuration to another environment:** `python -m otm export-config -e my_env` (or **Tools > Export configuration** in the application) writes the configuration in the database, in these same files, to a new zip file (`-o <file>` chooses where; an existing file is never overwritten). Unzip it into the new environment's private folder, so the files are in its `accounts-setup\` folder and deploy. Bank transactions and the ledger entries they made are not exported; a bank account's opening balance is. The zip holds private information.

| File | Table | Entry fields |
|------|-------|--------------|
| `bank-account-types.json` (`bankAccountTypes`) | `bank.account_type` | `id`, `name`, `description` |
| `banks.json` (`banks`) | `bank.bank` | `id`, `name`, `description`. Required; every `bank` in `bank-accounts.json` must be listed |
| `bank-file-formats.json` (`bankFileFormats`, optional) | `bank.bank_file_format` | `bank` (a bank name), `accountType` (a bank account type name), `fileFormat` (`ofx`, `anz_excel` or `anz_mortgage_excel`). Which file formats a bank has for which kind of account (a bank's OFX for a cash account can differ from its mortgage OFX); an import is refused for a format not listed. JSON is not supported yet |
| `ledger-account-types.json` (`ledgerAccountTypes`) | `books.account_type` | `id`, `name`, `description` |
| `gl-types.json` (`glTypes`) | `books.gl_type` | `id`, `name`, `description` |
| `import-rule-types.json` (`importRuleTypes`) | `bank.import_rule_type` | `id`, `name`, `description` (up to 2000 characters) |
| `chart-of-accounts.json` (`accounts`) | `books.account` | `code`, `type` (a ledger account type name), `description`, `openDate`, optional `closeDate` (default `2099-12-31`), optional `id` (only for account 0, which code refers to by primary key) |
| `system-accounts.json` (`systemAccounts`, optional) | `books.system_account` | `role` (`cash_in_transit`), `account` (the description of a chart account; skipped with a warning when the chart has none) |
| `bank-accounts.json` (`bankAccounts`, optional) | `bank.account`, plus its ledger account, link and opening balance | see below |
| `dates.json` (optional) | `dimension.dates` | `startDate` and `endDate`: the calendar the reports and Power BI use |
| `rules.json` (`rules`, optional) | `bank.import_rule`, its matching fields and its accounts | see below |

Names and descriptions are at most 50 characters; `id` and `code` values must be unique. Keep the shipped ids and names: stored functions and the import rules refer to them (for example the `Cash`, `Other Income`, `Other Expense` and `Bank Charges` accounts used by the rules in `rules.json`, and `Cash in Transit`, the asset account that the transfer rules (`bank.save_import_rule` with the transfer rule types) post to, so transfers between your own accounts reconcile on each bank's own dates; its balance is money that has left one account and not yet arrived in another). `Cash in Transit` is found by the **Setup > System accounts** choice, not by name: `system-accounts.json` makes new databases start with the account of that name chosen, and you can choose another asset account later. Add your own accounts below the defaults. The shipped chart also has the asset accounts `Shares`, `Property`, `KiwiSaver` and `Other Assets` as a starting point for things you buy or hold (an asset purchase rule or a bank transaction linked to an asset posts there; KiwiSaver is normally updated from the scheme's statement with a journal entry), and `Revaluation Surplus` for journal entries that revalue them; add more asset accounts (for example one per holding) as you need them. For buying a house it has `Solicitor Trust` (an asset: the deposit and settlement money held for you), `Mortgage` (a liability) and `Mortgage Interest` (an expense). For a credit card it has `Credit Card` (a liability, code `20002`, reused the same way by a bank account of type `credit` with `"ledgerAccount": { "accountCode": "20002" }`). To use `Mortgage` as the ledger account of a mortgage bank account, give that account `"ledgerAccount": { "accountCode": "20001" }` (an existing unused ledger account with that code is reused; the **Add bank account** page does the same). Default data never changes an existing database, so an environment that was deployed before these accounts were added creates them on the **Setup > Chart of accounts** page (or adds them to its private `chart-of-accounts.json` for new deployments).

**Upgrading an environment that has the old `30002 Bank Transfers` account:** before the next deploy, run `sql\migrations\01_inter_account_transfers.sql` once against the database with `psql`. It reclassifies that account as the asset `10002 Cash in Transit` and renames the transfer rule types, keeping existing entries intact. Also change the account in your private `chart-of-accounts.json` to match (otherwise default data adds `Bank Transfers` back), and update any private init script that calls `bank.insert_import_rule_gl_rules_transfer_in` / `_out` to call `bank.save_import_rule` (the old insert functions no longer exist).

**Upgrading an existing environment for `books.gl_type`:** `books.general_ledger.gl_type_id` now references the `books.gl_type` lookup table (`1` = Journal Entry, the default). Before the next deploy, run `init-environment.ps1` again (it copies the new `gl-types.json` into your private `accounts-setup\` and keeps your existing files), then run `sql\migrations\02_gl_type.sql` once against the database with `psql`. It adds the table and the foreign key; the deploy then adds the remaining GL types.

**Upgrading an existing environment for journal entries and asset purchases:** `books.insert_journal_entry_basic` has a new signature (account ids instead of names; the old version could not run), and `bank.insert_import_rule_gl_rules_asset_purchase` now only matches withdrawals. Both are plain functions that the next deploy replaces, so no migration is needed. Existing asset-purchase rules keep matching both directions; delete and re-add one from **Banking > Rules > Add rule** (Rule Type: Asset Purchase) if it should only match withdrawals.

**Upgrading an existing environment for splits and liability links:** `bank.transaction_split` is a new table, so the next deploy simply creates it; no migration is needed. The changed functions (`books.set_bank_transaction_account`, `books.insert_gl_entry_from_bank_transaction`, `bank.get_bank_transactions`) and the new ones (`books.check_bank_transaction_link`, `books.set_bank_transaction_split`) are replaced by the deploy.

**Upgrading an existing environment for OFX duplicate detection (`bank.transaction.fitid`):** before the next deploy, run `sql\migrations\05_bank_transaction_fitid.sql` once against the database with `psql`. It adds a nullable `fitid` column; existing rows keep NULL and are never matched as duplicates. Imports now fail when a file contains a transaction already imported, unless you run `python -m otm import ... --overwrite`.

**Upgrading an existing environment for the bank's order and running balances (`bank.transaction.file_sequence`):** before the next deploy, run `sql\migrations\06_bank_transaction_file_sequence.sql` once against the database with `psql`. It adds a nullable `file_sequence` column (the line's place in its import file, 1 = oldest) and numbers the existing rows in the order they were imported. The account transaction page then orders by processed date and file order, works the running balance out from the account's opening balance only, and groups transactions into months by processed date. The deploy replaces the changed functions (`bank.get_bank_transactions`, `bank.get_bank_transaction_months`, the three `bank.insert_bank_transaction_from_*`) and creates `bank.is_file_newest_first`.

**Upgrading an existing environment for the Cash in Transit system account (`books.system_account`):** a new table, so the next deploy creates it, and the deploy's default data chooses the account named `Cash in Transit` for the role if there is one (it never changes a choice already made). The transfer rule functions, `fact.inter_account_transfers`, `bank.link_transfer_transactions` and the other transfer link functions are replaced by the deploy. If your chart has no account named `Cash in Transit`, choose one in **Setup > System accounts** before using transfer rules or linking transfers. Transfers can only be linked when one of the two transactions is posted to that account, or both are uncategorised.

**Upgrading an existing environment for linked transfers (`bank.transfer_link`):** a new table, so the next deploy simply creates it; no migration is needed. `bank.get_bank_transactions` and the new `bank.link_transfer_transactions`, `bank.unlink_transfer_transaction`, `bank.get_transfer_link_candidates` and `bank.auto_link_transfer_transactions` are replaced or created by the deploy. Run **Banking > Link matching transfers** once to link the transfers already imported.

**Upgrading an existing environment for linked transfers posting to Cash in Transit:** no migration; the next deploy creates `bank.is_posted_uncategorised` and replaces `bank.link_transfer_transactions` (now returns an int), `bank.get_transfer_link_candidates` and `bank.auto_link_transfer_transactions` (now returns `linked_count` and `posted_count`). Linking a transfer now also posts an uncategorised side to Cash in Transit as a manual link, so **Banking > Link matching transfers** changes ledger entries; the next **Tools > Run monthly population** refreshes the reports.

**Upgrading an existing environment for uncategorised bank transactions:** transactions that no import rule matches used to be posted between the `uncategorised debit` and `uncategorised credit` accounts, so the bank account's own ledger account (and its **Balance sheet** line) missed them and did not match the bank balance. They now post between the bank account's ledger account and the uncategorised account. After the next deploy, use **Banking > Rules > Run rules** once to repost the existing transactions, then **Tools > Run monthly population** to refresh the reports.

**Upgrading an existing environment to `accounts-setup\`:** the start-up data folder used to be named after its set (`default-data\` or `test-data\`) and is now always `accounts-setup\`. Before the next deploy, rename that folder in the private folder to `accounts-setup` (if you have both, move the files of the set you use; the other is no longer read). Nothing else changes: `connection_strings.py`, `sample-bank-files\` (then called `bank-exports\`) and the database are untouched. Zips made by an older `export-config` hold a `default-data/` folder: unzip them and move the files into `accounts-setup\`.

**Upgrading an existing environment for the all-JSON default data:** the import rule types, the Cash in Transit system account choice, the dates calendar and the starting import rules used to be SQL in `sql/default-data/` (now removed) and are now `import-rule-types.json`, `system-accounts.json`, `dates.json` and `rules.json` in the private `accounts-setup\` folder. Before the next deploy run `.\init-environment.ps1 -Environment my_env` once to copy the missing files from the template (existing files are kept). `import-rule-types.json` is required, so the deploy stops with a message until the file exists. The other three are optional; a database that already has this data is unchanged either way. Check `rules.json` before deploying: a new entry is only added when no existing rule matches the same transactions, so a fresh copy of the starting rules adds nothing to a database that already has rules like them, but it does add any that you had deleted or never had. Delete entries you do not want, or empty the list (`{ "rules": [] }`), to add none.

**Upgrading an existing environment for multiple banks:** run `sql\migrations\08_bank_bank.sql` once (creates `bank.bank` and `bank.bank_file_format`, seeds ANZ and Kiwibank and the ANZ formats, adds `bank.account.bank_id` and sets existing accounts to ANZ). In the private `accounts-setup\` folder, copy `banks.json` (required) and `bank-file-formats.json` from `template\config-sets\default-data\accounts-setup\` (`init-environment.ps1 -Environment my_env` copies missing files), and add `"bank": "<name>"` to every entry of your `bank-accounts.json` (now required; the deploy stops with a message naming the entry otherwise). Accounts already in the database keep ANZ until you edit them under **Setup > Bank accounts**.

### Import rules (`accounts-setup\rules.json`)

The starting import rules, one entry per rule, added only when no existing rule matches the same transactions (initial data, like everything else here; rules made or edited in the application are never touched). `init-environment.ps1` copies the starter file: a `Bank Fee` rule plus match`: { `wildcard`: `%countdown%` }, which looks in every description field) posting to the `Groceries`, `Eating Out`, `Cars & Transport`, `Health & Beauty` and `House & Garden` expense accounts of the shipped chart."match": { "wildcard": "%countdown%" }`, which looks in every description field) posting to the `Groceries`, `Eating Out`, `Cars & Transport`, `Health & Beauty` and `House & Garden` expense accounts of the shipped chart. Their priorities are -100 for brand names, -150 for `%mobile%`, -200 for generic words (`%petrol%`, `%cafe%`, `%mobil%`) and -300 for local or short, ambiguous names, all above the type-based rules (-32766) and below any rule you make (0 or more); they contain no personal data. A database deployed before those accounts were added needs them created (**Setup > Chart of accounts**) before the rules can be added, or the deploy stops naming the missing account; delete the entries you do not want. Without a matching rule a transaction stays uncategorised until you link or categorise it. The test data has the common type-based rules (everything not matched by a more specific rule becomes `Other Expense`, `Other Income` or `Bank Charges`). Rules are tied to a bank account by its description, so a rule that names a bank account needs that account in `bank-accounts.json` (or already in the database).

```json
{
  "rules": [
    { "type": "expense", "priority": -32766, "cashAccount": "Cash", "account": "Other Expense", "match": { "type": "Eft-Pos" } },
    { "type": "income", "cashAccount": "My Current Account", "account": "Salary",
      "match": { "bankAccount": "My Current Account", "details": "%PAYROLL%" } },
    { "type": "transfer-out", "cashAccount": "My Current Account", "match": { "details": "MORTGAGE%" } }
  ]
}
```

- `type` (required): `expense`, `income`, `asset-purchase`, `transfer-in` or `transfer-out`, as on the **Banking > Rules** menu.
- `cashAccount` (optional): the bank side. Leave it out for any: the ledger account of whichever bank account the transaction is in (stored as the built-in `Cash` account, a placeholder that posting replaces), so one rule serves every bank account it applies to. Name a ledger account (an asset, or a liability such as a mortgage) only to force it.
- `account` (required, except for transfers): the expense, income or asset account. A transfer without it uses the **Setup > System accounts** Cash in Transit account.
- `priority` (optional, default 0, -32768 to 32767): higher priorities are evaluated first. `startDate` and `endDate` (optional) limit when the rule applies.
- `match` (optional): `bankAccount`, `bankAccountType` (`cash`, `credit` or `debt`: every bank account of that type; not together with `bankAccount`), `type`, `otherPartyAccount`, `details`, `particulars`, `code`, `reference`, `ofxName`, `ofxMemo`, `wildcard` (each optional; `%` and `_` are wildcards, as on the **Add rule** pages). A rule matches by `wildcard` (one pattern tested against the combined description: details, particulars, code, reference and OFX name and memo joined by spaces, lower case, with bank account numbers and runs of six or more digits removed) or by the individual text fields (`details`, `particulars`, `code`, `reference`, `ofxName`, `ofxMemo`), never both; `bankAccount`, `bankAccountType`, `type` and `isDeposit` narrow either kind. `isDeposit` (`true`, `false` or `null`; the default is withdrawals for expenses, asset purchases and transfers out, deposits for income and transfers in; asset purchases are always withdrawals).
- Two entries may not match exactly the same transactions (same `match`), and an unknown field name is an error, so a typo cannot silently widen a rule.

Rules are only ever added by deploy. To change a deployed rule, use **Banking > Rules > View rules > Edit**. `export-config` writes the rules that are in the database back into this format.

### Bank accounts (`accounts-setup\bank-accounts.json`)

Declares your bank accounts, the chart-of-accounts (general ledger) account each one posts to and each account's opening balance. You can instead (or later) add accounts in the app under **Setup > Bank accounts**; the file is only a way to start an environment with accounts in it. `init-environment.ps1` does not create this file: write it with your own accounts before the first deploy. A development or test environment can use the fictional sample accounts (ANZ Current, ...) of the `test-data` set's `bank-accounts.json` (same format) instead; see "The `test-data` set" above.

```json
{
  "bankAccounts": [
    {
      "description": "My Current Account",
      "type": "cash",
      "bank": "anz",
      "openDate": "2020-01-01",
      "closeDate": "2099-12-31",
      "externalFriendlyName": null,
      "externalUniqueIdentifier": null,
      "ledgerAccount": { "accountCode": "10101", "description": "My Current Account" },
      "openingBalance": 1250.00
    },
    {
      "description": "My Mortgage",
      "type": "debt",
      "bank": "kiwibank",
      "openDate": "2020-01-01",
      "ledgerAccount": { "accountCode": "20001" },
      "openingBalance": 350000.00
    }
  ]
}
```

Bank account fields:

- `description` (required, max 50): unique name; it identifies the account (a bank account with this description that already exists is skipped), and `otm import -a` matches it
- `type` (required): `cash`, `debt` or `credit`
- `bank` (required): the name of a bank in `banks.json` (for example `anz` or `kiwibank`); it decides which file formats an import accepts for the account
- `openDate` (required) and `closeDate` (default `2099-12-31`): `YYYY-MM-DD`
- `externalFriendlyName`, `externalUniqueIdentifier` (optional): the bank's name/identifier for the account; each must be unique
- `openingBalance` (optional, default 0, at most 2 decimal places): the balance on `openDate`, as the bank shows it: money held for `cash` accounts, money owed for `debt` and `credit` accounts (a negative number means overdrawn or in credit). It is posted to the general ledger when the bank account is created, as a system-generated general ledger entry (type 3) dated `openDate` between the ledger account and the `Opening Balance Equity` account (so that account must be in `chart-of-accounts.json`; it is in the shipped chart)
- `ledgerAccount` (required):
  - `accountCode` (required, max 10 characters): an existing ledger account with this code is reused unchanged (the shipped `20001` is the `Mortgage` liability), otherwise it is created. The **Add bank account** page reuses an existing account only if no bank account uses it, it is not built in and its type matches
  - `description` (optional, max 50): defaults to the bank account description; must be unique
  - `accountType` (optional): `asset` or `liability`. Default: `asset` for `cash`, `liability` for `debt` and `credit`
  - `openDate`, `closeDate` (optional): default to the bank account's dates

A bank account is created together with its ledger account, its link and its opening balance only if no bank account with that `description` exists; otherwise the entry is skipped completely and no opening balance is posted. Nothing is updated, so changing `type`, `openDate`, `ledgerAccount` or `openingBalance` in the file has no effect on a deployed account. The file says nothing about where bank files are: older files may still have `incomingFolder` and `format` entries, which are ignored.

## Importing bank files

Bank files (OFX, QFX, and ANZ Excel in the account or the mortgage layout) are imported into an existing bank account, and the format is worked out from the file. There are two ways, and no folder to set up:

- In the app: **Banking > Import bank files**: pick the bank account and any number of files.
- On the command line, one file into one account per call (run it again for each further file):

```powershell
python -m otm import -e my_env -a "My Current Account" -f C:\Downloads\statement.ofx
python -m otm import -e my_env -a "My Current Account" -f statement.ofx --overwrite  # replace transactions the file duplicates
```

The file is read from where it is and left there. Connection details come only from the environment; there are no `-db`/`-u`/`-p` flags.

**Upgrading an environment that imported from incoming folders:** nothing to migrate. `incomingFolder` and `format` in `accounts-setup\bank-accounts.json` are ignored, and the `bank-exports\` folders and the `processed` folders in them are no longer used or created (the test-data set's sample files are now in `sample-bank-files\`; an existing private folder keeps its `bank-exports\`): import files from wherever you keep them and delete the folders when you no longer need them.

Every successful import is recorded permanently in the new table `bank.import_file` (the file's bytes, hash, name, account, transaction count, date range and time); `python -m otm import-history` and the **Import bank files** page list them. It is a new table, so the next deploy creates it; no migration is needed, and imports made before it have no record. The `load.*` staging tables are emptied by every import and are not an audit.

**Upgrading an environment that already has `bank.import_file` (voiding imports):** an import made by mistake can be voided (`python -m otm void-import`, or **Void** on the **Import bank files** page) through the new function `bank.void_bank_import`, which the deploy creates. It needs two new columns, `voided_at` and `void_reason`. A database deployed after this change gets them with the table; one that already has the table needs `sql\migrations\07_import_file_void.sql` run once with `psql` before the next deploy (safe to re-run, and it does nothing if the table does not exist yet). The unused function `bank.purge_bank_import_from_everywhere` is gone from `sql/`; an existing database keeps it until you drop it.

## Keeping this up to date

Any change to the environment file fields, `otm-environment.ps1`, `init-environment.ps1`, `template\config-sets\`, anything under `src/otm/config/`, `src/otm/importing/` or `src/otm/cli.py`, or the `deploy.ps1` parameters/private-data steps must update this file, `environment.json.example`, and the Setup section of the root README.
