DROP FUNCTION IF EXISTS books.get_net_worth_by_month(date, int);
DROP FUNCTION IF EXISTS books.get_net_worth_by_month(date, int, boolean);

-- ============================================================
-- Function : books.get_net_worth_by_month(date, int, boolean)
-- ============================================================
-- Purpose  : Returns the net worth (asset accounts less liability accounts)
--            at the end of each of the last n months up to a date, for the
--            net worth trend report. Months before the first ledger entry
--            are left out, so a short history gives a short series.
--
-- Parameters
--   d_to      (date) : Any date in the last month to include. Required.
--   n_months  (int)  : How many months to return, 1 to 120. Defaults to 12.
--   b_exclude_revaluations (boolean) : TRUE leaves out revaluations, so the trend shows what you saved and borrowed
--                      rather than what your assets were worth. A revaluation is a journal entry (the whole
--                      grouping of ledger lines) that has a line on the built-in Revaluation Surplus account. A
--                      revaluation posted to income or expense instead is not recognised. Defaults to FALSE.
--
-- Returns  : TABLE
--              month_end    date    : Last day of the month.
--              assets       numeric : Asset balance at month_end (debits minus credits).
--              liabilities  numeric : Liability balance at month_end, as a positive amount owed.
--              net_worth    numeric : assets less liabilities.
--            Ordered oldest month first; no rows when the ledger is empty.
--
-- Usage
--   SELECT * FROM books.get_net_worth_by_month('2026-11-15');       -- the 12 months to November 2026
--   SELECT * FROM books.get_net_worth_by_month('2026-11-30', 24);
--   SELECT * FROM books.get_net_worth_by_month('2026-11-30', 12, TRUE);   -- without revaluations
--
-- Dependencies
--   Tables    : books.account, books.account_type, books.general_ledger
-- ============================================================
CREATE OR REPLACE FUNCTION books.get_net_worth_by_month(d_to date, n_months int DEFAULT 12, b_exclude_revaluations boolean DEFAULT FALSE)
RETURNS TABLE (
    month_end date,
    assets numeric,
    liabilities numeric,
    net_worth numeric
) AS $$
BEGIN
    -- Validate required parameters
    IF d_to IS NULL THEN
        RAISE EXCEPTION 'd_to must not be NULL'
            USING HINT = 'Pass any date in the last month to include';
    END IF;
    IF n_months IS NULL OR n_months < 1 OR n_months > 120 THEN
        RAISE EXCEPTION 'n_months must be between 1 and 120, received: %', n_months
            USING HINT = 'Omit n_months for the default of 12';
    END IF;

    RETURN QUERY
    -- One row per month end, oldest first
    WITH months AS (
        SELECT
            (date_trunc('month', d_to)::date + (gs.n * INTERVAL '1 month') + INTERVAL '1 month - 1 day')::date AS month_end
        FROM generate_series(1 - n_months, 0) AS gs(n)
    ),
    -- Only asset and liability entries count towards net worth
    ledger AS (
        SELECT
            gl.gl_date,
            t.account_type,
            gl.debit_amount - gl.credit_amount AS amount
        FROM books.general_ledger AS gl
            INNER JOIN books.account AS a ON gl.account_id = a.account_id
            INNER JOIN books.account_type AS t ON a.account_type_id = t.account_type_id
        WHERE t.account_type IN ('asset', 'liability')
            -- A revaluation is a whole journal entry with a line on Revaluation Surplus, so its asset line goes too
            AND NOT (COALESCE(b_exclude_revaluations, FALSE) AND gl.gl_grouping_id IN (
                SELECT rg.gl_grouping_id
                FROM books.general_ledger AS rg
                    INNER JOIN books.account AS ra ON ra.account_id = rg.account_id
                WHERE ra.description = 'Revaluation Surplus'))
    ),
    totals AS (
        SELECT
            m.month_end,
            COALESCE(SUM(l.amount) FILTER (WHERE l.account_type = 'asset'), 0) AS asset_total,
            COALESCE(-SUM(l.amount) FILTER (WHERE l.account_type = 'liability'), 0) AS liability_total
        FROM months AS m
            LEFT JOIN ledger AS l ON l.gl_date <= m.month_end
        -- Leave out months before the ledger starts
        WHERE m.month_end >= (SELECT MIN(gl2.gl_date) FROM books.general_ledger AS gl2)
        GROUP BY m.month_end
    )
    SELECT
        tt.month_end,
        tt.asset_total::numeric,
        tt.liability_total::numeric,
        (tt.asset_total - tt.liability_total)::numeric
    FROM totals AS tt
    ORDER BY tt.month_end;
END;
$$ LANGUAGE plpgsql;
