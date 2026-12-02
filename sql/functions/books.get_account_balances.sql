DROP FUNCTION IF EXISTS books.get_account_balances(date, date);

-- ============================================================
-- Function : books.get_account_balances(date, date)
-- ============================================================
-- Purpose  : Returns every general ledger account with its balance (total
--            debits minus total credits) up to a date, or over a date range.
--            It is the data source for the reports: a balance sheet and net
--            worth use the balance at a date, a profit and loss uses the
--            movement between two dates.
--
-- Parameters
--   d_from  (date) : First ledger date to include. NULL includes everything
--                    from the start, giving the balance at d_to.
--   d_to    (date) : Last ledger date to include. Required.
--
-- Returns  : TABLE
--              account_id    int     : Account primary key (books.account).
--              account_code  varchar : Account code with padding removed.
--              description   varchar : Account description.
--              account_type  varchar : Account type, e.g. 'asset', 'liability'.
--              open_date     date    : Date the account was opened.
--              close_date    date    : Date the account closes/closed.
--              balance       numeric : Debits minus credits in the range, 0 when there are no entries.
--            Only accounts with a non-zero balance, or that are open on d_to, are returned.
--
-- Usage
--   SELECT * FROM books.get_account_balances(NULL, '2026-06-30');          -- balances at 30 June 2026
--   SELECT * FROM books.get_account_balances('2026-04-01', '2026-06-30');  -- movement in the quarter
--
-- Dependencies
--   Tables    : books.account, books.account_type, books.general_ledger
-- ============================================================
CREATE OR REPLACE FUNCTION books.get_account_balances(d_from date, d_to date)
RETURNS TABLE (
    account_id int,
    account_code varchar,
    description varchar,
    account_type varchar,
    open_date date,
    close_date date,
    balance numeric
) AS $$
BEGIN
    -- Validate required parameters
    IF d_to IS NULL THEN
        RAISE EXCEPTION 'd_to must not be NULL'
            USING HINT = 'Pass the last ledger date to include';
    END IF;
    IF d_from IS NOT NULL AND d_from > d_to THEN
        RAISE EXCEPTION 'd_from (%) is after d_to (%)', d_from, d_to
            USING HINT = 'Pass d_from on or before d_to, or NULL for the balance at d_to';
    END IF;

    RETURN QUERY
    -- Aggregate the ledger once per account rather than per joined row
    WITH gl_totals AS (
        SELECT
            gl.account_id,
            SUM(gl.debit_amount - gl.credit_amount) AS total_balance
        FROM books.general_ledger AS gl
        WHERE gl.account_id IS NOT NULL
            AND gl.gl_date <= d_to
            AND (d_from IS NULL OR gl.gl_date >= d_from)
        GROUP BY gl.account_id
    )
    SELECT
        a.account_id,
        RTRIM(a.account_code)::varchar,
        a.description::varchar,
        t.account_type::varchar,
        a.open_date,
        a.close_date,
        COALESCE(g.total_balance, 0)::numeric
    FROM books.account AS a
        INNER JOIN books.account_type AS t ON a.account_type_id = t.account_type_id
        LEFT JOIN gl_totals AS g ON a.account_id = g.account_id
    -- An account shows while it has a balance or is open on the report date
    WHERE COALESCE(g.total_balance, 0) <> 0
        OR (a.open_date <= d_to AND a.close_date >= d_to)
    ORDER BY a.account_code;
END;
$$ LANGUAGE plpgsql;
