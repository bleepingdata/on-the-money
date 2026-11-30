DROP FUNCTION IF EXISTS books.get_chart_of_accounts(boolean);

-- ============================================================
-- Function : books.get_chart_of_accounts(boolean)
-- ============================================================
-- Purpose  : Returns the chart of accounts: every general ledger account with
--            its type, open/close dates, current balance (total debits minus
--            total credits) and number of ledger entries.
--
-- Parameters
--   b_include_closed  (boolean) : When TRUE, includes accounts whose
--                                 close_date is in the past. Defaults to FALSE.
--
-- Returns  : TABLE
--              account_id         int     : Account primary key (books.account).
--              account_code       varchar : Account code with padding removed.
--              description        varchar : Account description.
--              account_type       varchar : Account type, e.g. 'Asset', 'Liability'.
--              open_date          date    : Date the account was opened.
--              close_date         date    : Date the account closes/closed.
--              balance            numeric : Debits minus credits, 0 when there are no entries.
--              transaction_count  bigint  : Number of general ledger entries for the account.
--
-- Usage
--   SELECT * FROM books.get_chart_of_accounts();
--   SELECT * FROM books.get_chart_of_accounts(TRUE);
--
-- Dependencies
--   Tables    : books.account, books.account_type, books.general_ledger
-- ============================================================
CREATE OR REPLACE FUNCTION books.get_chart_of_accounts(b_include_closed boolean DEFAULT FALSE)
RETURNS TABLE (
    account_id int,
    account_code varchar,
    description varchar,
    account_type varchar,
    open_date date,
    close_date date,
    balance numeric,
    transaction_count bigint
) AS $$
BEGIN
    -- Validate required parameters
    IF b_include_closed IS NULL THEN
        RAISE EXCEPTION 'b_include_closed must not be NULL'
            USING HINT = 'Pass TRUE or FALSE, or omit the parameter to use the default';
    END IF;

    RETURN QUERY
    -- Aggregate the ledger once per account rather than per joined row
    WITH gl_totals AS (
        SELECT
            gl.account_id,
            SUM(gl.debit_amount - gl.credit_amount) AS total_balance,
            COUNT(*) AS gl_count
        FROM books.general_ledger AS gl
        WHERE gl.account_id IS NOT NULL
        GROUP BY gl.account_id
    )
    SELECT
        a.account_id,
        RTRIM(a.account_code)::varchar,
        a.description::varchar,
        t.account_type::varchar,
        a.open_date,
        a.close_date,
        COALESCE(g.total_balance, 0)::numeric,
        COALESCE(g.gl_count, 0)::bigint
    FROM books.account AS a
        INNER JOIN books.account_type AS t ON a.account_type_id = t.account_type_id
        LEFT JOIN gl_totals AS g ON a.account_id = g.account_id
    WHERE b_include_closed IS TRUE OR a.close_date >= current_date
    ORDER BY a.account_code;
END;
$$ LANGUAGE plpgsql;
