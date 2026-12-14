-- ============================================================
-- Migration : import rules for a bank account type, and rules with no cash account
-- ============================================================
-- Purpose   : A rule can now apply to every bank account of one type (cash, credit or debt: current and savings
--             accounts, credit cards, mortgages) instead of one named bank account or all of them. This adds
--             bank.import_rule_fields_to_match.bank_account_type_id, which the deployed bank.match_import_rules,
--             bank.save_import_rule, bank.insert_missing_import_rule and bank.get_import_rules use.
--             (A rule's cash account is optional now without a change to the data: no cash account is stored as the
--             built-in Cash placeholder, which posting already swaps for the transaction's own bank account.)
--
-- Run it ONCE against each existing database BEFORE the next deploy.ps1 run, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\16_import_rule_bank_account_type.sql
-- It is not run by deploy.ps1, because deploy never changes an existing table. Re-running is safe, and existing
-- rules keep matching exactly what they matched.
-- ============================================================

ALTER TABLE bank.import_rule_fields_to_match
    ADD COLUMN IF NOT EXISTS bank_account_type_id int2 NULL REFERENCES bank.account_type (bank_account_type_id);
