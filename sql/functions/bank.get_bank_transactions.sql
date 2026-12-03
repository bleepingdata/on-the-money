DROP FUNCTION IF EXISTS bank.get_bank_transactions(int, int, int);
DROP FUNCTION IF EXISTS bank.get_bank_transactions(int, int, int, date, date);

-- ============================================================
-- Function : bank.get_bank_transactions(int, int, int, date, date)
-- ============================================================
-- Purpose  : Returns the transaction history of one bank account,
--            newest first, with every descriptive field the bank supplied.
--            Paged so large histories can be loaded in batches, and
--            optionally limited to a range of transaction dates (e.g. one month).
--
-- Parameters
--   n_bank_account_id  (int)  : Bank account primary key (bank.account).
--   n_limit            (int)  : Maximum rows to return, 1 to 1000. Defaults to 200.
--   n_offset           (int)  : Rows to skip, 0 or more. Defaults to 0.
--   d_from_date        (date) : Earliest transaction_date to return, inclusive. NULL for no lower limit.
--   d_to_date          (date) : Latest transaction_date to return, inclusive. NULL for no upper limit.
--                               Running balances always use the full history, whatever the range.
--
-- Returns  : TABLE
--              transaction_id                   bigint  : Transaction primary key.
--              transaction_date                 date    : Date the transaction occurred.
--              processed_date                   date    : Date the bank processed it, may be NULL.
--              amount                           numeric : Transaction amount as supplied by the bank.
--              balance                          numeric : Account balance after the transaction as supplied by the bank, may be NULL.
--              running_balance                  numeric : Computed balance after the transaction. Anchored to the account's
--                                                         current ledger balance, so the newest row matches the account
--                                                         total; same-day rows follow transaction_id (the file order).
--              balance_variance                 numeric : balance minus running_balance on the last transaction of each
--                                                         date, NULL otherwise or when the bank gave no balance. Non-zero
--                                                         means the bank figures and our data disagree (missing or
--                                                         duplicated transaction, or a wrong opening balance).
--              bank_account_number              varchar : Account number on the bank record, may be NULL.
--              other_party_bank_account_number  varchar : Counterparty account number, may be NULL.
--              transaction_type                 varchar : Bank transaction type, may be NULL.
--              details                          varchar : Bank details field, may be NULL.
--              particulars                      varchar : Bank particulars field, may be NULL.
--              code                             varchar : Bank code field, may be NULL.
--              reference                        varchar : Bank reference field, may be NULL.
--              ofx_name                         varchar : OFX name field, may be NULL.
--              ofx_memo                         varchar : OFX memo field, may be NULL.
--              matched_import_rule_id           int     : Import rule that categorised it, NULL when none.
--              manual_account_id                int     : Account the user linked by hand, NULL when none.
--              ledger_account                   varchar : Description of the ledger account(s) on the non-bank side of the
--                                                         entry (e.g. 'uncategorised debit'), NULL when not in the ledger.
--              splits                           jsonb   : The user's split of the transaction between two accounts, as an array
--                                                         of { account_id, amount } (amount positive); NULL when not split.
--              transfer_link                    jsonb   : The other transaction of a transfer between the user's own bank
--                                                         accounts (see bank.link_transfer_transactions), as
--                                                         { transaction_id, bank_account_id, bank_account, transaction_date,
--                                                         amount, is_automatic }; NULL when not linked.
--
-- Usage
--   SELECT * FROM bank.get_bank_transactions(1);
--   SELECT * FROM bank.get_bank_transactions(1, 200, 200);
--   SELECT * FROM bank.get_bank_transactions(1, 1000, 0, DATE '2026-11-01', DATE '2026-11-30');
--
-- Dependencies
--   Tables    : bank.account, bank.transaction, bank.transaction_split, bank.transfer_link, books.general_ledger
-- ============================================================
CREATE OR REPLACE FUNCTION bank.get_bank_transactions(
    n_bank_account_id int,
    n_limit int DEFAULT 200,
    n_offset int DEFAULT 0,
    d_from_date date DEFAULT NULL,
    d_to_date date DEFAULT NULL
)
RETURNS TABLE (
    transaction_id bigint,
    transaction_date date,
    processed_date date,
    amount numeric,
    balance numeric,
    running_balance numeric,
    balance_variance numeric,
    bank_account_number varchar,
    other_party_bank_account_number varchar,
    transaction_type varchar,
    details varchar,
    particulars varchar,
    code varchar,
    reference varchar,
    ofx_name varchar,
    ofx_memo varchar,
    matched_import_rule_id int,
    manual_account_id int,
    ledger_account varchar,
    splits jsonb,
    transfer_link jsonb
) AS $$
DECLARE
    v_ledger_balance numeric;
BEGIN
    -- Validate required parameters
    IF n_bank_account_id IS NULL THEN
        RAISE EXCEPTION 'n_bank_account_id must not be NULL';
    END IF;

    IF n_limit IS NULL OR n_limit < 1 OR n_limit > 1000 THEN
        RAISE EXCEPTION 'n_limit must be between 1 and 1000, received: %', n_limit
            USING HINT = 'Request smaller pages and use n_offset to read further rows';
    END IF;

    IF n_offset IS NULL OR n_offset < 0 THEN
        RAISE EXCEPTION 'n_offset must be 0 or more, received: %', n_offset;
    END IF;

    IF d_from_date IS NOT NULL AND d_to_date IS NOT NULL AND d_from_date > d_to_date THEN
        RAISE EXCEPTION 'd_from_date % is after d_to_date %', d_from_date, d_to_date;
    END IF;

    -- ERRCODE P0002 (no_data_found) lets callers tell a missing account from other failures
    IF NOT EXISTS (SELECT 1 FROM bank.account AS a WHERE a.bank_account_id = n_bank_account_id) THEN
        RAISE EXCEPTION 'Bank account not found: %', n_bank_account_id
            USING ERRCODE = 'P0002',
                  HINT = 'Check that the account exists in bank.account';
    END IF;

    -- Current ledger balance (includes any opening balance) anchors the running balance to the account header figure
    SELECT COALESCE(SUM(gl.debit_amount - gl.credit_amount), 0)
    INTO v_ledger_balance
    FROM books.general_ledger AS gl
    WHERE gl.bank_account_id = n_bank_account_id;

    RETURN QUERY
    -- The windows run over the full history before LIMIT/OFFSET, so paged rows keep correct balances
    WITH running AS (
        SELECT
            bt.transaction_id,
            bt.transaction_date,
            bt.processed_date,
            bt.amount,
            bt.balance,
            -- Ledger balance minus everything after this row = balance after this row
            v_ledger_balance - SUM(bt.amount) OVER () + SUM(bt.amount) OVER (
                ORDER BY bt.transaction_date, bt.transaction_id
            ) AS running_balance,
            -- True on the last row of each date
            bt.transaction_date IS DISTINCT FROM LEAD(bt.transaction_date) OVER (
                ORDER BY bt.transaction_date, bt.transaction_id
            ) AS is_last_of_day
        FROM bank.transaction AS bt
        WHERE bt.bank_account_id = n_bank_account_id
    )
    SELECT
        bt.transaction_id,
        bt.transaction_date,
        bt.processed_date,
        bt.amount::numeric,
        bt.balance::numeric,
        r.running_balance::numeric,
        -- Compared only on the last row of a date: the bank's end-of-day balance does not depend on same-day order
        CASE WHEN bt.balance IS NOT NULL AND r.is_last_of_day THEN bt.balance - r.running_balance END::numeric,
        bt.bank_account_number::varchar,
        bt.other_party_bank_account_number::varchar,
        bt.type::varchar,
        bt.details::varchar,
        bt.particulars::varchar,
        bt.code::varchar,
        bt.reference::varchar,
        bt.ofx_name::varchar,
        bt.ofx_memo::varchar,
        bt.matched_import_rule_id,
        bt.manual_account_id,
        -- The ledger accounts on the non-bank side of the entry, i.e. where the money was categorised
        (SELECT string_agg(DISTINCT a.description, ', ' ORDER BY a.description)
            FROM books.general_ledger AS gl
                INNER JOIN books.account AS a ON gl.account_id = a.account_id
            WHERE gl.bank_transaction_id = bt.transaction_id
                AND gl.bank_account_id IS NULL)::varchar,
        (SELECT jsonb_agg(jsonb_build_object('account_id', s.account_id, 'amount', s.amount) ORDER BY s.transaction_split_id)
            FROM bank.transaction_split AS s
            WHERE s.transaction_id = bt.transaction_id),
        -- The other side of a transfer: the link stores the pair in id order, so pick whichever id is not this one
        (SELECT jsonb_build_object(
                'transaction_id', o.transaction_id,
                'bank_account_id', o.bank_account_id,
                'bank_account', oa.description,
                'transaction_date', o.transaction_date,
                'amount', o.amount,
                'is_automatic', tl.is_automatic)
            FROM bank.transfer_link AS tl
                INNER JOIN bank.transaction AS o
                    ON o.transaction_id = CASE WHEN tl.transaction_id_1 = bt.transaction_id
                                               THEN tl.transaction_id_2 ELSE tl.transaction_id_1 END
                INNER JOIN bank.account AS oa ON oa.bank_account_id = o.bank_account_id
            WHERE bt.transaction_id IN (tl.transaction_id_1, tl.transaction_id_2))
    FROM bank.transaction AS bt
        INNER JOIN running AS r ON bt.transaction_id = r.transaction_id
    WHERE bt.bank_account_id = n_bank_account_id
        AND (d_from_date IS NULL OR bt.transaction_date >= d_from_date)
        AND (d_to_date IS NULL OR bt.transaction_date <= d_to_date)
    -- transaction_id breaks ties so paging is stable for same-day transactions
    ORDER BY bt.transaction_date DESC, bt.transaction_id DESC
    LIMIT n_limit
    OFFSET n_offset;
END;
$$ LANGUAGE plpgsql;
