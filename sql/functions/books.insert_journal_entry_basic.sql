DROP FUNCTION IF EXISTS books.insert_journal_entry_basic;

-- ============================================================
-- Function : books.insert_journal_entry_basic(date, varchar, int4, numeric,
--              int4, numeric, int4, numeric, int4, numeric)
-- ============================================================
-- Purpose  : Posts a manual journal entry (GL type 1) with one debit and one credit,
--            and optionally a second debit and/or a second credit for a split. It
--            validates the entry and then posts it through books.insert_gl_entry_basic,
--            so every line shares one gl_grouping_id.
--
-- Parameters
--   d_gl_date              (date)    : Date of the entry.
--   s_memo                 (varchar) : Description of the entry; required.
--   n_debit_account_id     (int4)    : Primary debit account.
--   n_debit_amount         (numeric) : Primary debit amount, greater than zero.
--   n_credit_account_id    (int4)    : Primary credit account.
--   n_credit_amount        (numeric) : Primary credit amount, greater than zero.
--   n_debit_account_id_2   (int4)    : Optional second debit account.
--   n_debit_amount_2       (numeric) : Second debit amount; given with its account.
--   n_credit_account_id_2  (int4)    : Optional second credit account.
--   n_credit_amount_2      (numeric) : Second credit amount; given with its account.
--
-- Returns  : bigint — the gl_grouping_id shared by the entry's rows.
--
-- Usage
--   SELECT books.insert_journal_entry_basic(
--       d_gl_date := '2024-01-15',
--       s_memo := 'Revalue shares to market value',
--       n_debit_account_id := 21, n_debit_amount := 500.00,
--       n_credit_account_id := 30, n_credit_amount := 500.00
--   );
--
-- Dependencies
--   Tables    : books.account, books.account_type
--   Functions : books.insert_gl_entry_basic
--   Sequences : books.gl_grouping_seq
-- ============================================================
CREATE OR REPLACE FUNCTION books.insert_journal_entry_basic (
    d_gl_date date,
    s_memo varchar(256),
    n_debit_account_id int4,
    n_debit_amount numeric(16,2),
    n_credit_account_id int4,
    n_credit_amount numeric(16,2),
    n_debit_account_id_2 int4 DEFAULT NULL,
    n_debit_amount_2 numeric(16,2) DEFAULT NULL,
    n_credit_account_id_2 int4 DEFAULT NULL,
    n_credit_amount_2 numeric(16,2) DEFAULT NULL
)
RETURNS bigint AS $$
DECLARE
    v_line record;
BEGIN
    -- Validate required parameters
    IF d_gl_date IS NULL THEN
        RAISE EXCEPTION 'd_gl_date must not be NULL' USING ERRCODE = '22023';
    END IF;

    IF s_memo IS NULL OR btrim(s_memo) = '' THEN
        RAISE EXCEPTION 'A journal entry needs a memo'
            USING ERRCODE = '22023',
                  HINT = 'Describe why the entry is made';
    END IF;

    -- Each account and amount are given together, and amounts are positive
    FOR v_line IN
        SELECT * FROM (VALUES
            ('debit', n_debit_account_id, n_debit_amount, TRUE),
            ('credit', n_credit_account_id, n_credit_amount, TRUE),
            ('second debit', n_debit_account_id_2, n_debit_amount_2, FALSE),
            ('second credit', n_credit_account_id_2, n_credit_amount_2, FALSE)
        ) AS l (side, account_id, amount, is_required)
    LOOP
        IF v_line.is_required OR v_line.account_id IS NOT NULL OR v_line.amount IS NOT NULL THEN
            IF v_line.account_id IS NULL OR v_line.amount IS NULL THEN
                RAISE EXCEPTION 'The % line needs both an account and an amount (account %, amount %)',
                    v_line.side, v_line.account_id, v_line.amount
                    USING ERRCODE = '22023';
            END IF;

            IF v_line.amount <= 0 THEN
                RAISE EXCEPTION 'The % amount must be greater than zero, received: %', v_line.side, v_line.amount
                    USING ERRCODE = '22023',
                          HINT = 'Enter amounts as positive numbers; the side decides debit or credit';
            END IF;

            -- ERRCODE P0002 (no_data_found) lets callers tell a missing account from other failures
            IF NOT EXISTS (SELECT 1 FROM books.account AS a WHERE a.account_id = v_line.account_id) THEN
                RAISE EXCEPTION 'Account not found for the % line: %', v_line.side, v_line.account_id
                    USING ERRCODE = 'P0002',
                          HINT = 'Check that the account exists in books.account';
            END IF;

            -- The uncategorised and unknown accounts are holding places for bank transactions, not journal targets
            IF EXISTS (
                SELECT 1
                FROM books.account AS a
                    INNER JOIN books.account_type AS t ON a.account_type_id = t.account_type_id
                WHERE a.account_id = v_line.account_id
                    AND t.account_type = 'unknown'
            ) THEN
                RAISE EXCEPTION 'Account % cannot be used in a journal entry because its type is unknown', v_line.account_id
                    USING ERRCODE = '22023',
                          HINT = 'Choose an asset, liability, equity, revenue or expense account';
            END IF;
        END IF;
    END LOOP;

    IF n_debit_amount + COALESCE(n_debit_amount_2, 0) <> n_credit_amount + COALESCE(n_credit_amount_2, 0) THEN
        RAISE EXCEPTION 'Debits (%) do not equal credits (%)',
            n_debit_amount + COALESCE(n_debit_amount_2, 0), n_credit_amount + COALESCE(n_credit_amount_2, 0)
            USING ERRCODE = '22023',
                  HINT = 'A journal entry must balance';
    END IF;

    PERFORM books.insert_gl_entry_basic(
        n_gl_type_id := 1::int2, -- journal entry
        n_debit_account_id := n_debit_account_id,
        n_debit_amount := n_debit_amount,
        n_credit_account_id := n_credit_account_id,
        n_credit_amount := n_credit_amount,
        d_gl_date := d_gl_date,
        n_debit_account_id_2 := n_debit_account_id_2,
        n_debit_amount_2 := n_debit_amount_2,
        n_credit_account_id_2 := n_credit_account_id_2,
        n_credit_amount_2 := n_credit_amount_2,
        s_memo := btrim(s_memo)::varchar);

    -- insert_gl_entry_basic takes the next grouping id from the sequence once per entry, in this session
    RETURN currval('books.gl_grouping_seq');
END;
$$ LANGUAGE plpgsql;
