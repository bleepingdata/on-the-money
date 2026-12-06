# On The Money — TODO

- [x] Bank Transactions - support Cash In Transit as an option for mapping transactions
- [x] Turn COA into Balance Sheet and move Account add/update into Setup menu
- [x] Why does the COA summary Balance not always match the bank account balance for a bank account?  It seems to not include uncategorised transactions
- [x] Add bank transaction id (Tx) to the bank account line detail, and also as a live link on the account line detail

## House purchase and mortgage (gap analysis)

Target accounting: deposit to solicitor trust (Dr Solicitor Trust / Cr Bank); settlement (Dr Property / Cr Solicitor Trust / Cr Mortgage); regular payment split into principal and interest (Dr Mortgage / Dr Mortgage Interest / Cr Bank); or interest charged inside the mortgage account (Dr Mortgage Interest / Cr Mortgage) with the payment as a transfer; lump-sum payments and fees.

- [x] G1 Split a bank transaction across two accounts with explicit amounts (e.g. 3,000 payment = 800 Mortgage + 2,200 Mortgage Interest; 20,000 = 19,900 Mortgage + 100 Bank Charges). Done: `PUT /accounts/bank/transactions/<id>/split`, `bank.transaction_split`, **Split between two accounts...** on the account transaction page. Still open: a rule's GL matrix still ignores its second account/amount (G4), and a split is limited to two lines
- [x] G2 Allow a liability account as the target of a manual link/split (a withdrawal can only go to an expense or asset account today, so a direct mortgage payment needs the Cash in Transit workaround). Done: assets and liabilities are accepted for either direction by `books.check_bank_transaction_link`
- [x] G3 Rule-type pages/endpoints: not needed (rechecked). A mortgage's life is covered by existing features: deposit = bank transaction linked to `Solicitor Trust`; settlement = journal entry (Dr Property / Cr Solicitor Trust / Cr Mortgage; the journal page allows two lines a side); regular payment = split (Mortgage + Mortgage Interest); interest charged inside the mortgage account = journal entry (Dr Mortgage Interest / Cr Mortgage) with the payment linked to `Mortgage`; lump sum and fees = split. Principal and interest change every month, so a fixed rule cannot post them. The SQL-only loan rule functions were retired instead (G4). The inter-account-transfer-in/-out functions are not mortgage related and stay
- [x] G4 Retired `bank.insert_import_rule_gl_rules_loan_drawdown`, `_loan_interest`, `_loan_repayment` and `_interest_only_loan_repayment`, and import rule types 2, 3, 4 and 7 (default data and `lookups.py`). Existing databases keep those rows and any rules using them
- [x] G5 Retired `books.process_month_end_mortgage`
- [x] G6 Template chart of accounts: add `Solicitor Trust` (asset 10003), `Mortgage` (liability 20001) and `Mortgage Interest` (expense 50001). `Property` and `Bank Charges` already exist. The Add bank account page now reuses an unused chart account of the matching type, like the default data (so a mortgage bank account can use `Mortgage`)
- [x] G7 Retired `bank.account_debt_type` and `bank.debt_type` with the `debt-types` lookup page, `debt-types.json` default data and docs. Existing databases keep the tables (deploy never drops them)
- [x] G8 Reconcile mortgage principal: no new feature needed. The `Mortgage` account's transactions page (`/chart-of-accounts/<id>`) shows a running balance per entry to compare with the lender's statement. Mention it in the help topic (G9)
- [x] G9 Help topic "House purchase and mortgage" (`house-and-mortgage`) with the five steps and the $500k example, written around bank transaction links/splits and journal entries, plus the running-balance check against the lender's statement

## Next improvements

- [x] N3 Refactor reporting. Done: the **Reports** menu (listed in `otm.web.reports`, so a report is one entry plus its route and template), `/reports/balance-sheet` with a year/month selector over the ledger's history, `GET /accounts/books/balances` (balance at a date, or movement between two dates, for N4 and N5) and `GET /accounts/books/date-range`, shared `static/js/reports.js` and `_report_period.html`, and ledger back links that return to the report at the same month (`?from=<slug>&period=YYYY-MM`)
- [x] N4 Net worth report. Done: `/reports/net-worth` (assets less liabilities at the end of a chosen year and month, same selectors and `?period=` as the balance sheet, built on `GET /accounts/books/balances`), the `net-worth` help topic, and the shared `otmReports.addSection`. It needed no new endpoint, so its API tests are the page, the back link and the existing balances endpoint tests
- [x] N5 Profit and loss report. Done: `/reports/profit-and-loss` (income and expense accounts over a month, year to date or a whole year, with year/month selectors over the history, drill-down to account entries that returns to the same period, and the uncategorised net shown separately), built on `GET /accounts/books/balances?from=&to=`; the `profit-and-loss` help topic. A free year/month range is not supported
- [x] N6 Net worth - last 12 months. Done: `/reports/net-worth-trend` (an area chart and table of the net worth at the end of each of the 12 months up to a chosen year and month, months before the first ledger entry left out), `GET /accounts/books/net-worth-by-month` backed by `books.get_net_worth_by_month`, the shared SVG chart helper `static/js/charts.js` (theme colours only) and the `net-worth-trend` help topic

## Credit cards

A card is already modelled: a bank account of type `credit` whose ledger account is a liability (`bank.account` + `books.account` linked by `bank.bank_account_gl_account_link`). Posting follows the sign of the amount: a negative amount (purchase) credits the card liability, a positive one (payment or refund) debits it, so the ledger balance equals the OFX `LEDGERBAL` (for example -126.84 = 126.84 owing). A sample card OFX (`CREDITCARDMSGSRSV1`/`CCSTMTRS`, only `ACCTID` in `CCACCTFROM`, no bank or branch id) parses with the importer's own logic (`ofxparse` gives empty routing, branch and type) and purchases come out negative. Not yet run through a database.

- [ ] C1 Template chart of accounts: add `Credit Card` (liability, `20002`) to `template/default-data/chart-of-accounts.json`, so an Add bank account of type `credit` reuses it, like `Mortgage`
- [x] C2 Default rules mis-posted card payments and refunds. Done in `books.insert_gl_entry_from_bank_transaction`: the shipped default rules name the built-in `Cash` account as a placeholder for the bank side, so their entries went to `Cash` instead of the bank account's own ledger account (a card purchase would not have increased the card liability). That side now posts to the bank account's linked ledger account, and a deposit that the default income rule would have posted to income, on a liability account (card payment or refund, loan advance), stays on `uncategorised credit`. Run **Rules > Run rules** to repost existing transactions: entries that went to `Cash` move to the bank accounts. Explained in the Import rules help topic.
- [x] C3 End-to-end check on a development database: import the sample card OFX, confirm purchases credit the card liability, payments debit it, fees and currency charges categorise as expenses, the card's ledger balance equals the file's `LEDGERBAL`, and re-importing the same dates replaces rather than duplicates. Add a unit test for the credit-card OFX parse (account id only, negative purchases)
- [x] C5 Credit card OFX import failed when monthly files overlap (shared transaction date, rows already in the ledger). Done: `bank.transaction.fitid` (migration `05_bank_transaction_fitid.sql`); the OFX import matches duplicates by `FITID` only, so same-date items from other statements are kept. Any import (OFX or ANZ Excel, which still matches on date) that duplicates existing transactions now fails whole with a message (`bank.remove_duplicate_bank_transactions`); `python -m otm import ... --overwrite` replaces them, with their ledger entries and manual links/splits. Rows imported before `fitid` existed have NULL and never match.
- [x] C4 Credit card help topic (`credit-cards`): add the card as a bank account of type `credit`, import its OFX (overlapping statements, `--overwrite`), pay it from the cheque account with the transfer rules, categorise fees, refunds and interest, and compare the balance with the statement

## Import bank files from the web app

Goal: a user imports a bank file from the **web app** in a few clicks: pick the file on their device, pick (or let the app pick) the account, import, see the result. The command line (`python -m otm import`) stays for power users; both must use the same import code, so behaviour (duplicate refusal, `--overwrite`, rules, GL posting) is identical.

Design constraint: today the browser, web server, Python, PostgreSQL and bank files are on one laptop, but the target is an ordinary website on an internet server, with the user's browser on another device and the bank files downloaded to that device. So the web import must be a browser **upload** (multipart), never a server-side path or the incoming folders (those and the private-folder mapping are CLI-only). It must also be safe for a hosted site: size limit, file type check, no files kept on disk beyond the request (parse from memory or a temp file deleted afterwards), CSRF and login as for other routes, one import at a time per database (the Excel staging tables are shared) and no use of the single global connection's open transaction by other requests.

Gap analysis (reuse: the SQL layer, `b_overwrite`, duplicate message, login/CSRF, `otm.fetchJson`/`csrfHeaders`, `POST /rules/apply`, `PUT /summary/populate`, nav and help patterns):

- [ ] I1 Refactor the importers (`otm.importing.ofx`, `.excel`) into a parse step (file bytes or file object to rows) and a load step that takes a connection instead of `EnvironmentSettings`, so the CLI and the web route call the same functions. The Excel load should run in one transaction (no separate SQLAlchemy engine, no commit between staging and posting) and not insert row by row (`chunksize=1`). Make the post-import steps consistent: OFX does not refresh the monthly summary but Excel does
- [ ] I2 Work out the file format without the private `bank-accounts.json`: OFX/QFX by extension, ANZ Excel layout (account or mortgage) by the sheet's column headers; unsupported files get a clear message
- [ ] I3 `POST /accounts/bank/<id>/import` (multipart file, optional `overwrite`): size limit, import in one transaction, 409 with the database's duplicate message and hint when the file duplicates transactions, result with the count imported, the date range and how many are uncategorised. Missing optional libraries (`ofxparse`, `pandas`, `sqlalchemy`, the `[import]` extra) give a clear error. Tests in `tests/test-api.ps1` with a small OFX fixture, plus unit tests for parsing without a database (including the credit-card OFX: account id only, negative purchases)
- [ ] I4 Choose the account: the user always picks it from a list; nothing is decided from the file. An OFX `ACCTID` cannot be trusted to identify the account (a card file seen had it partly masked, and the mask character may differ from what the user typed as the external unique identifier), so it is not used to pick or reject an account. Optional, to avoid mistakes: show the file's account id beside the chosen account for the user to eyeball, and default the list to the account last imported into
- [ ] I5 Page: **Tools > Import bank file** (file picker, account, **Import**; on a duplicate refusal show the message and an **Import again and overwrite** button with a warning that links, splits and ledger entries are replaced; after success offer **Run rules**). All through the new endpoint, no inline styles. Update the Setup and tools help topic and the README route list
- [ ] I6 Decide later: a dry run (how many transactions are new and how many already imported) before importing; keeping the uploaded file (for audit) once the app runs on a server; whether to import for several accounts at once

## OFX parsing library

`ofxparse` (jseutter, latest release 0.21 in May 2021) is the only OFX parser used (`otm.importing.ofx.parse_ofx`). It reads the body as ASCII unless an SGML `ENCODING:` header says otherwise, so it does not properly support OFX 2 (XML) files: the masked card number `•••• 4321` failed an import, now worked around by passing non-ASCII text as character references. It also needs a regex to repair an empty `<NAME>` tag and a warning filter because it parses XML with an HTML parser.

- [ ] O1 Evaluate a replacement or successor and, if it is better, move `parse_ofx` to it (the unit tests in `tests/test_ofx_import.py` are the safety net; keep the function's output shape). Options (PyPI checked December 2026):
    - `ofxparse2` 0.2.2 (April 2025): ruled out. A small single-maintainer fork of `ofxparse` that adds `chardet` encoding detection (for Brazilian banks), pins `beautifulsoup4==4.9.3` (older than the `XMLParsedAsHTMLWarning` import in `otm.importing.ofx`), lists test tools as runtime requirements, has no declared licence and installs the same module name `ofxparse`, so it clashes with the original
    - `ofxtools` 1.1.2 (November 2026, actively maintained): reads and writes OFX 1.x (SGML) and 2.x (XML), QFX, validates against the OFX spec and returns typed values (`Decimal`, `datetime`). Its parser `OFXTree` uses the XML/SGML encoding declarations. The licence is **GPL-3.0**, which needs a decision before adding it as a dependency; the API differs from `ofxparse` (statement transactions are `STMTTRN`/`CCSTMTTRNRS` models), so the importer needs real changes and card, bank and investment statements need checking
    - Do nothing: keep `ofxparse` plus the workaround, and add a regression fixture for each odd bank file as it turns up
  Decide after trying the two real files that broke so far (a card with masked account number, a statement with an empty `<NAME>`) and reviewing the licence. If a new library is chosen, change the `[import]` extra in `pyproject.toml`, `README.md` and `environments/README.md`

## Default data

- [ ] remove default data for rules
- [ ] consider merging all default data in scripts into equivalent json files. Think about purpose of default data.

## Hacks

- [ ] review hack to excel file handles and tidy up comments

## Power BI

- [ ] integrate Power BI report into solution and resolve bug with fact.bank_transfers keys