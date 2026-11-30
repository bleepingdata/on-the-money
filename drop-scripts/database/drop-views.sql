DROP VIEW IF EXISTS dimension.account;
DROP VIEW IF EXISTS dimension.account_type;
DROP VIEW IF EXISTS dimension.months;
DROP VIEW IF EXISTS dimension.bank_account;

DROP VIEW IF EXISTS fact.account_balance;
DROP VIEW IF EXISTS fact.account_movement;
DROP VIEW IF EXISTS fact.transaction;
DROP VIEW IF EXISTS fact.uncategorised_transactions;
DROP VIEW IF EXISTS fact.gl_entries;
DROP VIEW IF EXISTS fact.inter_account_transfers;
DROP VIEW IF EXISTS fact.cash_balance;
DROP VIEW IF EXISTS fact.bank_account_balance;
DROP VIEW IF EXISTS fact.account_summary_by_month;


