-- ============================================================
-- Migration : bank.transaction.manual_account_id
-- ============================================================
-- Purpose   : Upgrades an existing database so that a bank transaction can carry an
--             income or expense account linked by hand through the web app.
--
-- Run it ONCE against each existing database BEFORE the next deploy.ps1 run, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\03_bank_transaction_manual_account.sql
-- It is not run by deploy.ps1, because deploy never changes an existing table.
-- Re-running is safe, and on a new database it does nothing harmful.
-- ============================================================

ALTER TABLE bank.transaction
    ADD COLUMN IF NOT EXISTS manual_account_id int4 NULL REFERENCES books.account (account_id);
