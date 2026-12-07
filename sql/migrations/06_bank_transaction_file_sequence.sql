-- ============================================================
-- Migration : bank.transaction.file_sequence
-- ============================================================
-- Purpose   : Upgrades an existing database so that bank transactions keep the order of the lines in the
--             file they were imported from. Running balances follow that order (see bank.get_bank_transactions).
--
-- Run it ONCE against each existing database BEFORE the next deploy.ps1 run, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\06_bank_transaction_file_sequence.sql
-- It is not run by deploy.ps1, because deploy never changes an existing table.
-- Re-running is safe, and on a new database it does nothing harmful.
--
-- Existing rows are numbered in transaction_id order within their import. Earlier imports gave
-- transaction_id in file order (oldest first), so this keeps the order they already had. Rows are only
-- numbered where file_sequence is NULL, so nothing already numbered is changed.
-- ============================================================

ALTER TABLE bank.transaction
    ADD COLUMN IF NOT EXISTS file_sequence int4 NULL;

UPDATE bank.transaction AS t
SET file_sequence = n.file_sequence
FROM (
    SELECT
        bt.transaction_id,
        ROW_NUMBER() OVER (
            PARTITION BY bt.bank_account_id, bt.import_identifier
            ORDER BY bt.transaction_id
        )::int4 AS file_sequence
    FROM bank.transaction AS bt
) AS n
WHERE t.transaction_id = n.transaction_id
    AND t.file_sequence IS NULL;
