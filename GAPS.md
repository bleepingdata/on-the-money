# On The Money — Gaps to a fully featured home or sole-trader finance app

What the app does today: imports bank files (OFX, ANZ Excel), categorises transactions with import rules, keeps a double-entry general ledger with a chart of accounts, supports manual links, two-way splits and journal entries, and shows a balance sheet, bank balances, search and in-app help.

This document lists what is still missing compared with a complete personal or sole-trader bookkeeping app. Planned, scoped work is tracked in [TODO.md](TODO.md); each gap here is a candidate to become a TODO item. Every feature that is built still needs an API endpoint, a web page, API tests and help (see the project instructions).

## Bank transactions and rules

- **Splits across more than two lines.** A split is limited to two accounts. A mortgage payment of principal + interest + fee needs three. Extend `bank.transaction_split` and `PUT /accounts/bank/transactions/<id>/split` to take a list of lines that must sum to the transaction amount, update the split dialog on the account transaction page (add/remove line rows, running "remaining" total), the API tests in `tests/test-api.ps1` and the help topic.
- **Import rules that post a fixed second line.** A rule's second account/amount in its GL matrix is ignored (the open item from G1 in [TODO.md](TODO.md)). Honouring it would let a recurring payment with a known fixed part (for example a monthly account fee inside a payment) be categorised automatically. Add the field to the import-rules page and API, apply it in `bank.process_import_rules_for_transaction`, and cover it in the API tests and the import-rules help topic.
- **Editing rules.** Rules can be added and deleted but not edited or re-prioritised from the UI.
- **Bank reconciliation.** There is no statement-balance check that marks transactions as reconciled and shows what is outstanding. OFX files carry a statement balance (`LEDGERBAL`) that the import ignores; comparing it with the ledger balance would catch missing or duplicated transactions on every account, cards included.
- **Duplicate and overlap detection** beyond what the import identifier already prevents, for example the same transaction arriving from two different file formats.
- **More import formats.** Only OFX and ANZ Excel are supported; no generic CSV with column mapping (card providers often give only CSV), QIF or other banks' layouts, and no per-account "flip the sign" option for files that show purchases as positive amounts (a credit card file must show purchases as negative, as OFX does). No automatic bank feed.
- **Recurring and scheduled transactions**, and forecasting of upcoming payments from them.
- **Attachments.** No receipts, invoices or statements stored against a transaction or journal entry.

## Reporting

- Net worth, profit and loss and a Reports menu are built (see [TODO.md](TODO.md)), as is a last-12-months net worth chart.
- **Comparative and trend reports**: this month against last month or last year, monthly columns, and trend charts for income, expenses and spending by category (only net worth has one).
- **Cash flow statement** and a **trial balance**.
- **Budgets** with budget against actual by account and period.
- **Charts and dashboards** on the summary page (spending by category, income against expenses).
- **Export** of any report or ledger to CSV or PDF.
- **Financial or tax year** selection (for example April to March) rather than only calendar months and years.

## Accounting

- **Period close and locking.** Nothing stops an entry being posted into a finished month or year, and there is no year-end close that rolls the profit and loss into equity.
- **Opening balances** as a guided step for a new environment.
- **Accruals and prepayments**, and **depreciation** of fixed assets with an asset register.
- **Revaluation helpers** for shares and property (today a manual journal entry).
- **Multi-currency** accounts and exchange-rate gains and losses.
- **Audit trail.** Journal entries and links can be deleted or changed with no record of who changed what and when.
- **Journal entries with more than two lines a side** and **reversing or recurring journals**.

## Tax and compliance

- **GST/VAT**: tax codes on transactions, GST returns and a tax-inclusive/exclusive view of amounts.
- **Income tax support**: tax-year summaries, provisional tax estimates, and separating business from private spending for a sole trader.
- **Mixed-use expenses** such as home office, vehicle or phone with a business-use percentage.
- **Owner's drawings and contributions** as a guided flow for a sole trader.
- **Records retention** and an accountant export (for example a trial balance plus ledger in a standard format).

## Sole-trader business features

- **Invoicing and quotes**, customers and suppliers, accounts receivable and payable, ageing reports and payment matching against bank deposits.
- **Bills and purchase orders**, and **expense claims**.
- **Inventory** and **job or project tracking**.
- **Payroll and contractor payments**, if the trader employs anyone.

## Home finance features

- **Debt and loan tracking** beyond the manual mortgage flow: amortisation schedules, interest calculation, payoff projections.
- **Savings goals** and **investment tracking** with holdings, prices, dividends and return on investment.
- **Net worth targets** and **retirement or what-if planning**.
- **Shared households**: more than one person with their own logins, permissions and shared accounts.

## Platform and operations

- **Multiple users and roles.** One shared password today.
- **Multiple entities** (personal and business) in one install, each with its own chart and reports.
- **Backup and restore** from the app, and **data export and import** to move between environments.
- **Mobile-friendly layout** and quick entry of cash transactions on a phone.
- **Notifications** for large or unusual transactions, uncategorised items and overdue bills.
- **Search and filtering** of the ledger by amount, date range and account across all accounts (search covers bank transactions only today).
- **Test coverage of the web pages**: the API tests are PowerShell and need a running server; the page scripts have no automated tests.
