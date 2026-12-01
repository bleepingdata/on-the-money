# On The Money — TODO

- [x] Bank Transactions - support Cash In Transit as an option for mapping transactions
- [x] Turn COA into Balance Sheet and move Account add/update into Setup menu
- [x] Why does the COA summary Balance not always match the bank account balance for a bank account?  It seems to not include uncategorised transactions
- [x] Add bank transaction id (Tx) to the bank account line detail, and also as a live link on the account line detail

## House purchase and mortgage (gap analysis)

Target accounting: deposit to solicitor trust (Dr Solicitor Trust / Cr Bank); settlement (Dr Property / Cr Solicitor Trust / Cr Mortgage); regular payment split into principal and interest (Dr Mortgage / Dr Mortgage Interest / Cr Bank); or interest charged inside the mortgage account (Dr Mortgage Interest / Cr Mortgage) with the payment as a transfer; lump-sum payments and fees.

- [x] G1 Split a bank transaction across two accounts with explicit amounts (e.g. 3,000 payment = 800 Mortgage + 2,200 Mortgage Interest; 20,000 = 19,900 Mortgage + 100 Bank Charges). Done: `PUT /accounts/bank/transactions/<id>/split`, `bank.transaction_split`, **Split between two accounts...** on the account transaction page. Still open: a rule's GL matrix still ignores its second account/amount (G4), and a split is limited to two lines
- [x] G2 Allow a liability account as the target of a manual link/split (a withdrawal can only go to an expense or asset account today, so a direct mortgage payment needs the Cash in Transit workaround). Done: assets and liabilities are accepted for either direction by `books.check_bank_transaction_link`
- [ ] G3 Web pages and endpoints for the rule types that are SQL-only today: loan-drawdown, loan-interest, loan-repayment, interest-only-loan-repayment, inter-account-transfer-in/-out (rule 7: every feature has an endpoint and a page)
- [ ] G4 `bank.insert_import_rule_gl_rules_loan_repayment` never uses its principal account (the whole payment is debited to interest payable), so it relies on month-end. Fix, or retire in favour of explicit-amount splits (G1)
- [ ] G5 `books.process_month_end_mortgage` has no caller (no CLI command, endpoint or page). Wire it up or retire it
- [x] G6 Template chart of accounts: add `Solicitor Trust` (asset 10003), `Mortgage` (liability 20001) and `Mortgage Interest` (expense 50001). `Property` and `Bank Charges` already exist. The Add bank account page now reuses an unused chart account of the matching type, like the default data (so a mortgage bank account can use `Mortgage`)
- [ ] G7 `bank.account_debt_type` (principal and interest accounts per debt) is only read for the lookup page's usage count. Use it (e.g. for the principal/interest split) or retire it
- [ ] G8 Reconcile mortgage principal: compare the ledger balance of a debt account with the lender's statement balance
- [ ] G9 Help topic "House purchase and mortgage" with the five steps and the $500k example. Update help for each gap as it is closed (rule 8)