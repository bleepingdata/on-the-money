-- ============================================================
-- Migration : drop books.account.bank_account_id
-- ============================================================
-- Purpose   : Removes a column nothing needs. A bank account is linked to its ledger account by
--             bank.bank_account_gl_account_link; books.account.bank_account_id was set in one place only and
--             only ever tested for NULL. sql/tables no longer creates it and no code reads or writes it.
--
-- Optional. Run it ONCE against an existing database to tidy up, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\10_drop_account_bank_account_id.sql
-- It is not run by deploy.ps1, because deploy never drops anything from an existing database.
-- Re-running is safe.
-- ============================================================

ALTER TABLE books.account DROP COLUMN IF EXISTS bank_account_id;
