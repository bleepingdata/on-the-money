-- ============================================================
-- Migration : drop fact.cash_balance
-- ============================================================
-- Purpose   : Removes the fact.cash_balance view from an existing database. Nothing used it, and it only summed
--             the built-in Cash account, which no longer collects the bank side of default-rule entries.
--
-- Run it ONCE against each existing database, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\04_drop_cash_balance_view.sql
-- It is not run by deploy.ps1, because deploy never drops objects. New databases never create the view.
-- Re-running is safe.
-- ============================================================

DROP VIEW IF EXISTS fact.cash_balance;
