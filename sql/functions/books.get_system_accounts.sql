DROP FUNCTION IF EXISTS books.get_system_accounts;

-- ============================================================
-- Function : books.get_system_accounts()
-- ============================================================
-- Purpose  : Lists every system role with the ledger account chosen for it, for the Setup > System accounts
--            page. A role with no account chosen is still listed, with NULL account columns.
--
-- Parameters
--   None
--
-- Returns  : TABLE
--              system_account_role  varchar : The role, e.g. 'cash_in_transit'.
--              account_id           int4    : The chosen account, NULL when none.
--              account_code         varchar : Its code, NULL when none.
--              description          varchar : Its description, NULL when none.
--
-- Usage
--   SELECT * FROM books.get_system_accounts();
--
-- Dependencies
--   Tables    : books.account, books.system_account
-- ============================================================
CREATE OR REPLACE FUNCTION books.get_system_accounts ()
RETURNS TABLE (
    system_account_role varchar,
    account_id int4,
    account_code varchar,
    description varchar
) AS $$
BEGIN
    RETURN QUERY
    -- The roles the app knows; keep in step with ck_system_account_role on books.system_account
    SELECT
        r.role::varchar,
        a.account_id,
        trim(a.account_code)::varchar,
        a.description::varchar
    FROM (VALUES ('cash_in_transit')) AS r(role)
        LEFT JOIN books.system_account AS sa ON sa.system_account_role = r.role
        LEFT JOIN books.account AS a ON a.account_id = sa.account_id
    ORDER BY r.role;
END;
$$ LANGUAGE plpgsql;
