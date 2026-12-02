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

- [ ] N1 Split a bank transaction across more than two lines (e.g. a mortgage payment = principal + interest + fee). Extend `bank.transaction_split` and `PUT /accounts/bank/transactions/<id>/split` to take a list of lines that must sum to the transaction amount, update the split dialog on the account transaction page (add/remove line rows, running "remaining" total), the API tests in `tests/test-api.ps1` and the help topic
- [ ] N2 Let an import rule post a fixed second line: honour a rule's second account/amount in its GL matrix (the open item from G1), so a recurring payment with a known fixed part (e.g. a monthly account fee inside a payment) is categorised automatically. Add the field to the import-rules page and API, apply it in `bank.process_import_rules_for_transaction`, and cover it in the API tests and the import-rules help topic
