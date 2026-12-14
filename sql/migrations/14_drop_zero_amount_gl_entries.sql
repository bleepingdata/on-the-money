-- ============================================================
-- Migration : remove ledger entries of zero-amount bank transactions
-- ============================================================
-- Purpose   : A zero-amount bank line (for example a mortgage interest rate change) moves no money, and
--             books.insert_gl_entry_from_bank_transaction no longer posts it. This deletes the
--             entries that were posted before then, which sit on Uncategorised money in/out.
--
-- Run it ONCE against each existing database, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\14_drop_zero_amount_gl_entries.sql
-- It is not run by deploy.ps1, because deploy never changes existing rows.
-- Re-running is safe: once the entries are gone nothing matches.
-- ============================================================

DELETE FROM books.general_ledger AS gl
USING bank.transaction AS bt
WHERE gl.bank_transaction_id = bt.transaction_id
    AND bt.amount = 0;
