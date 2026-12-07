DROP FUNCTION IF EXISTS bank.get_bank_transaction_months(int);

-- ============================================================
-- Function : bank.get_bank_transaction_months(int)
-- ============================================================
-- Purpose  : Lists the calendar months that have transactions for one bank
--            account, newest first, so a page can show one month at a time.
--            A transaction belongs to the month it was processed in (its
--            transaction date when it has no processed date), the same date
--            the ledger and bank.get_bank_transactions use.
--
-- Parameters
--   n_bank_account_id  (int) : Bank account primary key (bank.account).
--
-- Returns  : TABLE
--              month_start        date : First day of the month.
--              transaction_count  int  : Number of transactions processed in that month.
--
-- Usage
--   SELECT month_start, transaction_count FROM bank.get_bank_transaction_months(1);
--
-- Dependencies
--   Tables    : bank.account, bank.transaction
-- ============================================================
CREATE OR REPLACE FUNCTION bank.get_bank_transaction_months(n_bank_account_id int)
RETURNS TABLE (
    month_start date,
    transaction_count int
) AS $$
BEGIN
    IF n_bank_account_id IS NULL THEN
        RAISE EXCEPTION 'n_bank_account_id must not be NULL';
    END IF;

    -- ERRCODE P0002 (no_data_found) lets callers tell a missing account from other failures
    IF NOT EXISTS (SELECT 1 FROM bank.account AS a WHERE a.bank_account_id = n_bank_account_id) THEN
        RAISE EXCEPTION 'Bank account not found: %', n_bank_account_id
            USING ERRCODE = 'P0002',
                  HINT = 'Check that the account exists in bank.account';
    END IF;

    RETURN QUERY
    SELECT
        date_trunc('month', COALESCE(bt.processed_date, bt.transaction_date))::date,
        COUNT(*)::int
    FROM bank.transaction AS bt
    WHERE bt.bank_account_id = n_bank_account_id
    GROUP BY date_trunc('month', COALESCE(bt.processed_date, bt.transaction_date))
    ORDER BY date_trunc('month', COALESCE(bt.processed_date, bt.transaction_date)) DESC;
END;
$$ LANGUAGE plpgsql;
