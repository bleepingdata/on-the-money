-- ============================================================
-- Migration : Bank transfers -> inter-account transfers / Cash in Transit
-- ============================================================
-- Purpose   : Upgrades an existing database from the old "Bank Transfers" equity
--             account and the bank-transfer-in / bank-transfer-out rule types.
--             The account becomes the asset "Cash in Transit", and the rule types
--             and objects use the term "inter-account transfer".
--
-- Run it ONCE against each existing database BEFORE the next deploy.ps1 run, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\01_inter_account_transfers.sql
-- It is not run by deploy.ps1, because deploy never changes existing rows.
-- Run before the deploy, so that default data does not create a second
-- "Cash in Transit" account. Re-running is safe, and on a new database nothing
-- matches so nothing changes.
--
-- The account keeps its account_id, so existing GL entries and import rules stay
-- attached and do not need re-posting.
-- ============================================================

-- Reclassify the clearing account from equity to asset and rename it
UPDATE books.account
SET description = 'Cash in Transit',
    account_code = '10002',
    account_type_id = (SELECT account_type_id FROM books.account_type WHERE account_type = 'asset')
WHERE description = 'Bank Transfers'
    AND NOT EXISTS (SELECT 1 FROM books.account WHERE description = 'Cash in Transit');

-- Rename the import rule types
UPDATE bank.import_rule_type
SET import_rule_type = 'inter-account-transfer-in',
    description = 'A transfer into a bank account from another of your own accounts'
WHERE import_rule_type = 'bank-transfer-in';

UPDATE bank.import_rule_type
SET import_rule_type = 'inter-account-transfer-out',
    description = 'A transfer out of a bank account to another of your own accounts'
WHERE import_rule_type = 'bank-transfer-out';

-- Remove objects that were renamed, which the deploy would otherwise leave behind
DROP VIEW IF EXISTS fact.bank_transfers;
DROP FUNCTION IF EXISTS bank.insert_import_rule_gl_rules_transfer_in;
DROP FUNCTION IF EXISTS bank.insert_import_rule_gl_rules_transfer_out;
