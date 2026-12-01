DROP FUNCTION IF EXISTS books.get_gl_transactions(int, int, int);

-- ============================================================
-- Function : books.get_gl_transactions(int, int, int)
-- ============================================================
-- Purpose  : Returns the general ledger entries of one account, newest first,
--            with a running balance. Paged so large histories can be loaded
--            in batches.
--
-- Parameters
--   n_account_id  (int) : Account primary key (books.account).
--   n_limit       (int) : Maximum rows to return, 1 to 1000. Defaults to 200.
--   n_offset      (int) : Rows to skip, 0 or more. Defaults to 0.
--
-- Returns  : TABLE
--              gl_id                   bigint  : General ledger entry primary key.
--              gl_date                 date    : Date of the entry.
--              gl_grouping_id          bigint  : Groups related entries together.
--              gl_type_id              smallint: GL entry type (books.gl_type).
--              gl_type_description     varchar : Description of the GL entry type, e.g. Journal Entry; NULL if the type row is missing.
--              memo                    varchar : Entry memo, may be NULL.
--              debit_amount            numeric : Debit amount, 0 when a credit.
--              credit_amount           numeric : Credit amount, 0 when a debit.
--              running_balance         numeric : Account balance (debits minus credits) after this entry.
--              bank_transaction_id     bigint  : Source bank transaction, NULL when none.
--              matched_import_rule_id  int     : Import rule that categorised it, NULL when none.
--              bank_account_id         int     : Bank account of the source bank transaction, NULL when none.
--              bank_transaction_date   date    : Transaction date of the source bank transaction, NULL when none.
--
-- Usage
--   SELECT * FROM books.get_gl_transactions(1);
--   SELECT * FROM books.get_gl_transactions(1, 200, 200);
--
-- Dependencies
--   Tables    : books.account, books.general_ledger, books.gl_type, bank.transaction
-- ============================================================
CREATE OR REPLACE FUNCTION books.get_gl_transactions(
    n_account_id int,
    n_limit int DEFAULT 200,
    n_offset int DEFAULT 0
)
RETURNS TABLE (
    gl_id bigint,
    gl_date date,
    gl_grouping_id bigint,
    gl_type_id smallint,
    gl_type_description varchar,
    memo varchar,
    debit_amount numeric,
    credit_amount numeric,
    running_balance numeric,
    bank_transaction_id bigint,
    matched_import_rule_id int,
    bank_account_id int,
    bank_transaction_date date
) AS $$
BEGIN
    -- Validate required parameters
    IF n_account_id IS NULL THEN
        RAISE EXCEPTION 'n_account_id must not be NULL';
    END IF;

    IF n_limit IS NULL OR n_limit < 1 OR n_limit > 1000 THEN
        RAISE EXCEPTION 'n_limit must be between 1 and 1000, received: %', n_limit
            USING HINT = 'Request smaller pages and use n_offset to read further rows';
    END IF;

    IF n_offset IS NULL OR n_offset < 0 THEN
        RAISE EXCEPTION 'n_offset must be 0 or more, received: %', n_offset;
    END IF;

    -- ERRCODE P0002 (no_data_found) lets callers tell a missing account from other failures
    IF NOT EXISTS (SELECT 1 FROM books.account AS a WHERE a.account_id = n_account_id) THEN
        RAISE EXCEPTION 'Account not found: %', n_account_id
            USING ERRCODE = 'P0002',
                  HINT = 'Check that the account exists in books.account';
    END IF;

    RETURN QUERY
    SELECT
        gl.gl_id,
        gl.gl_date,
        gl.gl_grouping_id,
        gl.gl_type_id,
        t.description::varchar,
        gl.memo::varchar,
        gl.debit_amount::numeric,
        gl.credit_amount::numeric,
        -- The window runs over the full history before LIMIT/OFFSET, so paged rows keep correct balances
        SUM(gl.debit_amount - gl.credit_amount) OVER (
            ORDER BY gl.gl_date, gl.gl_id
        )::numeric AS running_balance,
        gl.bank_transaction_id,
        gl.matched_import_rule_id,
        bt.bank_account_id,
        bt.transaction_date
    FROM books.general_ledger AS gl
        -- LEFT JOIN so an entry is never hidden (and balances stay right) if its type row is missing
        LEFT JOIN books.gl_type AS t ON gl.gl_type_id = t.gl_type_id
        LEFT JOIN bank.transaction AS bt ON gl.bank_transaction_id = bt.transaction_id
    WHERE gl.account_id = n_account_id
    -- gl_id breaks ties so paging is stable for same-day entries
    ORDER BY gl.gl_date DESC, gl.gl_id DESC
    LIMIT n_limit
    OFFSET n_offset;
END;
$$ LANGUAGE plpgsql;
