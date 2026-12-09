-- ============================================================
-- Migration : drop bank.get_bank_account_balance_summary
-- ============================================================
-- Purpose   : Removes the function behind the "Totals by account type" table of the old Summary page. The page and
--             the GET /accounts/bank/summary endpoint that read it are gone, and sql/functions no longer creates it.
--
-- Optional. Run it ONCE against an existing database to tidy up, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\09_drop_bank_account_balance_summary.sql
-- It is not run by deploy.ps1, because deploy never drops anything from an existing database.
-- Re-running is safe.
-- ============================================================

DROP FUNCTION IF EXISTS bank.get_bank_account_balance_summary(boolean);
