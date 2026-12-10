-- ============================================================
-- Migration : faster import rules (ledger index and rule update time)
-- ============================================================
-- Purpose   : Upgrades an existing database for the faster books.apply_import_rules:
--             1. An index on books.general_ledger (bank_transaction_id). Posting a transaction deletes its
--                entries by that column, and with no index every one of those scanned the whole ledger, so
--                adding a rule and running the rules took minutes on a large database.
--             2. bank.import_rule.row_update_date, set when a rule is changed, so that running the rules
--                re-posts only the entries written before their rule last changed.
--
-- Run it ONCE against each existing database BEFORE the next deploy.ps1 run, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\12_import_rules_performance.sql
-- It is not run by deploy.ps1, because deploy never changes an existing table. The deployed functions need the
-- column, so a deploy without the migration makes saving a rule fail.
-- Re-running is safe, and on a new database it does nothing harmful.
--
-- Every existing rule gets the time of the migration as its update time, so the next "Run rules" re-posts every
-- transaction once (as it always did); after that only changes are re-posted.
-- ============================================================

ALTER TABLE bank.import_rule
    ADD COLUMN IF NOT EXISTS row_update_date timestamp NOT NULL
        CONSTRAINT df_bank_import_rule_update_dt DEFAULT (current_timestamp);

CREATE INDEX IF NOT EXISTS ix_general_ledger_bank_transaction
    ON books.general_ledger (bank_transaction_id)
    WHERE bank_transaction_id IS NOT NULL;

ANALYZE books.general_ledger;
