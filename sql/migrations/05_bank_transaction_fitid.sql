-- ============================================================
-- Migration : bank.transaction.fitid
-- ============================================================
-- Purpose   : Upgrades an existing database so that OFX imports can recognise a transaction
--             they already loaded by its FITID, instead of by its date.
--
-- Run it ONCE against each existing database BEFORE the next deploy.ps1 run, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\05_bank_transaction_fitid.sql
-- It is not run by deploy.ps1, because deploy never changes an existing table.
-- Re-running is safe, and on a new database it does nothing harmful.
-- Existing rows keep a NULL fitid and are never matched as duplicates.
-- ============================================================

ALTER TABLE bank.transaction
    ADD COLUMN IF NOT EXISTS fitid varchar(50) NULL;
