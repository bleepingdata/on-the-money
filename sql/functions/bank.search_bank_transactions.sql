DROP FUNCTION IF EXISTS bank.search_bank_transactions(varchar, numeric, numeric, date, date, int, int, int);

-- ============================================================
-- Function : bank.search_bank_transactions(varchar, numeric, numeric, date, date, int, int, int)
-- ============================================================
-- Purpose  : Finds bank transactions, across every bank account or in one, by the words in
--            their description and/or by amount, newest first by the date the bank
--            processed them (their transaction date when not processed), the date the
--            ledger and the account pages use. Meant for "where did that
--            payment go?" questions on a household-sized history, so it is a plain scan
--            with no index or full-text machinery.
--
-- Parameters
--   s_search_text      (varchar) : Words to look for. Every word must appear (in any order, ignoring case)
--                                  in the transaction type (the description shown when nothing else is filled), details, particulars, code, reference, OFX name, OFX memo or
--                                  other party account number of the transaction. NULL or blank for no text filter.
--   n_amount_min       (numeric) : Smallest amount to return, compared with the size of the amount so that
--                                  deposits and withdrawals both match (45.20 finds +45.20 and -45.20). NULL for no lower limit.
--   n_amount_max       (numeric) : Largest amount to return, compared the same way. NULL for no upper limit.
--                                  Use the same value for n_amount_min and n_amount_max to find an exact amount.
--   d_from_date        (date)    : Earliest processed date (transaction date when not processed) to return, inclusive.
--                                  NULL for no lower limit.
--   d_to_date          (date)    : Latest processed date (transaction date when not processed) to return, inclusive.
--                                  NULL for no upper limit.
--   n_bank_account_id  (int)     : Limit the search to this bank account (bank.account). NULL for every account.
--   n_limit            (int)     : Maximum rows to return, 1 to 500. Defaults to 100.
--   n_offset           (int)     : Rows to skip, 0 or more. Defaults to 0.
--
--   At least one of s_search_text, n_amount_min and n_amount_max must be given; the dates and the
--   account only narrow a search.
--
-- Returns  : TABLE
--              transaction_id                   bigint  : Transaction primary key.
--              bank_account_id                  int     : Bank account the transaction belongs to.
--              bank_account                     varchar : Description of that bank account.
--              transaction_date                 date    : Date the transaction occurred.
--              processed_date                   date    : Date the bank processed it, may be NULL.
--              amount                           numeric : Transaction amount as supplied by the bank (negative for a withdrawal).
--              transaction_type                 varchar : Bank transaction type, may be NULL.
--              details                          varchar : Bank details field, may be NULL.
--              particulars                      varchar : Bank particulars field, may be NULL.
--              code                             varchar : Bank code field, may be NULL.
--              reference                        varchar : Bank reference field, may be NULL.
--              ofx_name                         varchar : OFX name field, may be NULL.
--              ofx_memo                         varchar : OFX memo field, may be NULL.
--              other_party_bank_account_number  varchar : Counterparty account number, may be NULL.
--              ledger_account                   varchar : Description of the ledger account(s) on the non-bank side of the
--                                                         entry (e.g. 'uncategorised debit'), NULL when not in the ledger.
--              total_count                      bigint  : Number of transactions that matched in all, before n_limit and n_offset.
--
-- Usage
--   SELECT * FROM bank.search_bank_transactions('countdown');
--   SELECT * FROM bank.search_bank_transactions(NULL, 45.20, 45.20);
--   SELECT * FROM bank.search_bank_transactions('power bill', 100, 250, DATE '2026-01-01', DATE '2026-06-30', 1);
--
-- Dependencies
--   Tables    : bank.account, bank.transaction, books.general_ledger, books.account
-- ============================================================
CREATE OR REPLACE FUNCTION bank.search_bank_transactions(
    s_search_text varchar DEFAULT NULL,
    n_amount_min numeric DEFAULT NULL,
    n_amount_max numeric DEFAULT NULL,
    d_from_date date DEFAULT NULL,
    d_to_date date DEFAULT NULL,
    n_bank_account_id int DEFAULT NULL,
    n_limit int DEFAULT 100,
    n_offset int DEFAULT 0
)
RETURNS TABLE (
    transaction_id bigint,
    bank_account_id int,
    bank_account varchar,
    transaction_date date,
    processed_date date,
    amount numeric,
    transaction_type varchar,
    details varchar,
    particulars varchar,
    code varchar,
    reference varchar,
    ofx_name varchar,
    ofx_memo varchar,
    other_party_bank_account_number varchar,
    ledger_account varchar,
    total_count bigint
) AS $$
DECLARE
    v_words text[];
BEGIN
    -- Validate parameters
    IF n_limit IS NULL OR n_limit < 1 OR n_limit > 500 THEN
        RAISE EXCEPTION 'n_limit must be between 1 and 500, received: %', n_limit
            USING HINT = 'Request smaller pages and use n_offset to read further rows';
    END IF;

    IF n_offset IS NULL OR n_offset < 0 THEN
        RAISE EXCEPTION 'n_offset must be 0 or more, received: %', n_offset;
    END IF;

    IF n_amount_min IS NOT NULL AND n_amount_min < 0 THEN
        RAISE EXCEPTION 'n_amount_min must be 0 or more, received: %', n_amount_min
            USING HINT = 'Amounts are compared by size, so withdrawals match their positive value';
    END IF;

    IF n_amount_max IS NOT NULL AND n_amount_max < 0 THEN
        RAISE EXCEPTION 'n_amount_max must be 0 or more, received: %', n_amount_max
            USING HINT = 'Amounts are compared by size, so withdrawals match their positive value';
    END IF;

    IF n_amount_min IS NOT NULL AND n_amount_max IS NOT NULL AND n_amount_min > n_amount_max THEN
        RAISE EXCEPTION 'n_amount_min % is more than n_amount_max %', n_amount_min, n_amount_max;
    END IF;

    IF d_from_date IS NOT NULL AND d_to_date IS NOT NULL AND d_from_date > d_to_date THEN
        RAISE EXCEPTION 'd_from_date % is after d_to_date %', d_from_date, d_to_date;
    END IF;

    -- Blank text is no text filter, so a lone space does not satisfy the "something to search for" rule
    IF btrim(COALESCE(s_search_text, '')) <> '' THEN
        v_words := regexp_split_to_array(lower(btrim(s_search_text)), '\s+');
    END IF;

    IF v_words IS NULL AND n_amount_min IS NULL AND n_amount_max IS NULL THEN
        RAISE EXCEPTION 'Nothing to search for'
            USING HINT = 'Give some text to find in the description, or an amount or range of amounts';
    END IF;

    -- ERRCODE P0002 (no_data_found) lets callers tell a missing account from other failures
    IF n_bank_account_id IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM bank.account AS a WHERE a.bank_account_id = n_bank_account_id) THEN
        RAISE EXCEPTION 'Bank account not found: %', n_bank_account_id
            USING ERRCODE = 'P0002',
                  HINT = 'Check that the account exists in bank.account';
    END IF;

    RETURN QUERY
    SELECT
        bt.transaction_id,
        bt.bank_account_id,
        ba.description::varchar,
        bt.transaction_date,
        bt.processed_date,
        bt.amount::numeric,
        bt.type::varchar,
        bt.details::varchar,
        bt.particulars::varchar,
        bt.code::varchar,
        bt.reference::varchar,
        bt.ofx_name::varchar,
        bt.ofx_memo::varchar,
        bt.other_party_bank_account_number::varchar,
        -- The ledger accounts on the non-bank side of the entry, i.e. where the money was categorised
        (SELECT string_agg(DISTINCT a.description, ', ' ORDER BY a.description)
            FROM books.general_ledger AS gl
                INNER JOIN books.account AS a ON gl.account_id = a.account_id
            WHERE gl.bank_transaction_id = bt.transaction_id
                AND gl.bank_account_id IS NULL)::varchar,
        -- Counted over every match, before LIMIT/OFFSET, so the caller can say "showing 100 of 340"
        COUNT(*) OVER ()
    FROM bank.transaction AS bt
        INNER JOIN bank.account AS ba ON bt.bank_account_id = ba.bank_account_id
        -- The searchable description is every text field the bank may have filled, in lower case
        CROSS JOIN LATERAL (
            SELECT lower(concat_ws(' ', bt.type, bt.details, bt.particulars, bt.code, bt.reference,
                                   bt.ofx_name, bt.ofx_memo, bt.other_party_bank_account_number)) AS haystack
        ) AS d
    WHERE (n_bank_account_id IS NULL OR bt.bank_account_id = n_bank_account_id)
        AND (d_from_date IS NULL OR COALESCE(bt.processed_date, bt.transaction_date) >= d_from_date)
        AND (d_to_date IS NULL OR COALESCE(bt.processed_date, bt.transaction_date) <= d_to_date)
        AND (n_amount_min IS NULL OR abs(bt.amount) >= n_amount_min)
        AND (n_amount_max IS NULL OR abs(bt.amount) <= n_amount_max)
        -- Every word must be found somewhere in the description; strpos avoids escaping LIKE wildcards
        AND (v_words IS NULL OR NOT EXISTS (
            SELECT 1 FROM unnest(v_words) AS w(word) WHERE strpos(d.haystack, w.word) = 0
        ))
    -- Newest first by processed date, then in the bank's order (the import, then the place in its file) like the
    -- account page; transaction_id breaks ties so paging is stable
    ORDER BY COALESCE(bt.processed_date, bt.transaction_date) DESC, bt.import_identifier DESC,
        bt.file_sequence DESC NULLS LAST, bt.transaction_date DESC, bt.transaction_id DESC
    LIMIT n_limit
    OFFSET n_offset;
END;
$$ LANGUAGE plpgsql;
