DROP FUNCTION IF EXISTS bank.get_transfer_link_candidates;

-- ============================================================
-- Function : bank.get_transfer_link_candidates(int8)
-- ============================================================
-- Purpose  : Lists the bank transactions that could be the other side of a transfer with the given
--            transaction: in a different bank account, the same amount with the opposite sign,
--            dated within 3 days (the files give dates, not times, so 3 days is the closest to
--            72 hours) and not already linked to another transaction. Closest dates come first.
--            A transaction that is already linked, or has a zero amount, has no candidates.
--
-- Parameters
--   n_transaction_id  (int8) : The bank transaction to find a match for.
--
-- Returns  : TABLE
--              transaction_id    bigint  : Candidate's primary key.
--              bank_account_id   int     : Its bank account.
--              bank_account      varchar : Description of that bank account.
--              transaction_date  date    : Date the candidate occurred.
--              amount            numeric : Its amount (the opposite of the given transaction's).
--              details, particulars, code, reference, ofx_name, ofx_memo varchar : The bank's description
--                                          fields, each may be NULL.
--              day_difference    int     : Whole days between the two transaction dates, 0 to 3.
--
-- Raises   : no_data_found (P0002) when the transaction does not exist.
--
-- Usage
--   SELECT * FROM bank.get_transfer_link_candidates(12345);
--
-- Dependencies
--   Tables    : bank.account, bank.transaction, bank.transfer_link
--   Functions : bank.link_transfer_transactions (keep its 3 day limit in step with c_max_days)
-- ============================================================
CREATE OR REPLACE FUNCTION bank.get_transfer_link_candidates ( n_transaction_id int8 )
RETURNS TABLE (
    transaction_id bigint,
    bank_account_id int,
    bank_account varchar,
    transaction_date date,
    amount numeric,
    details varchar,
    particulars varchar,
    code varchar,
    reference varchar,
    ofx_name varchar,
    ofx_memo varchar,
    day_difference int
) AS $$
DECLARE
    c_max_days constant int := 3;
    v_transaction bank.transaction%ROWTYPE;
BEGIN
    IF n_transaction_id IS NULL THEN
        RAISE EXCEPTION 'n_transaction_id must not be NULL'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    SELECT * INTO v_transaction FROM bank.transaction AS bt WHERE bt.transaction_id = n_transaction_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Bank transaction not found: %', n_transaction_id
            USING ERRCODE = 'P0002', HINT = 'Check that the transaction exists in bank.transaction';
    END IF;

    -- Nothing to match for a zero amount, or a transaction that already has its link
    IF v_transaction.amount = 0 OR EXISTS (
        SELECT 1 FROM bank.transfer_link AS tl WHERE n_transaction_id IN (tl.transaction_id_1, tl.transaction_id_2)
    ) THEN
        RETURN;
    END IF;

    RETURN QUERY
    SELECT
        c.transaction_id,
        c.bank_account_id,
        a.description::varchar,
        c.transaction_date,
        c.amount::numeric,
        c.details::varchar,
        c.particulars::varchar,
        c.code::varchar,
        c.reference::varchar,
        c.ofx_name::varchar,
        c.ofx_memo::varchar,
        abs(c.transaction_date - v_transaction.transaction_date)::int
    FROM bank.transaction AS c
        INNER JOIN bank.account AS a ON a.bank_account_id = c.bank_account_id
    WHERE c.bank_account_id <> v_transaction.bank_account_id
        AND c.amount = -v_transaction.amount
        AND abs(c.transaction_date - v_transaction.transaction_date) <= c_max_days
        AND NOT EXISTS (
            SELECT 1 FROM bank.transfer_link AS tl WHERE c.transaction_id IN (tl.transaction_id_1, tl.transaction_id_2)
        )
    ORDER BY abs(c.transaction_date - v_transaction.transaction_date), c.transaction_date, c.transaction_id;
END;
$$ LANGUAGE plpgsql;
