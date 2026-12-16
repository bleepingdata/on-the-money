-- ============================================================
-- Migration : expose bank account type in the report dimension
-- ============================================================
-- Purpose   : Include cash, credit, and debt in dimension.bank_account so Power BI can
--             aggregate bank balances by type.
--
-- Run it ONCE against each existing database AFTER deploying the updated SQL view, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\20_dimension_bank_account_type.sql
-- Re-running is safe.
-- ============================================================

CREATE OR REPLACE VIEW dimension.bank_account
AS
SELECT a.bank_account_id,
    a.description,
    a.open_date,
    a.close_date,
    t.bank_account_type
FROM bank.account AS a
    INNER JOIN bank.account_type AS t ON a.bank_account_type_id = t.bank_account_type_id;
