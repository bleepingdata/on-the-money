DROP FUNCTION IF EXISTS books.set_bank_transaction_split;

-- ============================================================
-- Function : books.set_bank_transaction_split(int8, int4, numeric, int4, numeric)
-- ============================================================
-- Purpose  : Splits a bank transaction by hand between two accounts on the non-bank side of
--            its ledger entry, with an explicit amount for each, and reposts its general
--            ledger entry. For example a 3,000.00 mortgage payment can be 800.00 to the
--            Mortgage liability (principal) and 2,200.00 to Mortgage Interest (expense). Each
--            account follows the rules of books.check_bank_transaction_link. The two amounts
--            are positive and must add up to the amount of the transaction (without its sign).
--            The split is stored in bank.transaction_split and import rules do not replace it
--            afterwards. It replaces any single account link
--            (books.set_bank_transaction_account); linking an account, or passing NULL to that
--            function, removes the split.
--
-- Parameters
--   n_transaction_id  (int8)    : The bank transaction to split.
--   n_account_id_1    (int4)    : The first account.
--   n_amount_1        (numeric) : The first amount, greater than zero.
--   n_account_id_2    (int4)    : The second account, different from the first.
--   n_amount_2        (numeric) : The second amount, greater than zero.
--
-- Returns  : void
--
-- Usage
--   -- A 3,000.00 withdrawal: 800.00 principal and 2,200.00 interest
--   PERFORM books.set_bank_transaction_split(12345, 21, 800.00, 54, 2200.00);
--
-- Dependencies
--   Tables    : bank.transaction, bank.transaction_split
--   Functions : books.check_bank_transaction_link, books.insert_gl_entry_from_bank_transaction
-- ============================================================
CREATE OR REPLACE FUNCTION books.set_bank_transaction_split (
    n_transaction_id int8,
    n_account_id_1 int4,
    n_amount_1 numeric(16,2),
    n_account_id_2 int4,
    n_amount_2 numeric(16,2)
)
RETURNS void AS $$
DECLARE
    v_amount numeric(16,2);
BEGIN
    -- Validate required parameters
    IF n_account_id_1 IS NULL OR n_account_id_2 IS NULL THEN
        RAISE EXCEPTION 'A split needs two accounts, received: % and %', n_account_id_1, n_account_id_2
            USING ERRCODE = '22023';
    END IF;

    IF n_amount_1 IS NULL OR n_amount_2 IS NULL OR n_amount_1 <= 0 OR n_amount_2 <= 0 THEN
        RAISE EXCEPTION 'Both split amounts must be greater than zero, received: % and %', n_amount_1, n_amount_2
            USING ERRCODE = '22023',
                  HINT = 'Enter amounts without a sign; the transaction decides debit or credit';
    END IF;

    IF n_account_id_1 = n_account_id_2 THEN
        RAISE EXCEPTION 'Both split lines use account %', n_account_id_1
            USING ERRCODE = '22023',
                  HINT = 'Use the single account link instead, or choose two different accounts';
    END IF;

    -- Raises when the transaction or either account cannot be used
    PERFORM books.check_bank_transaction_link(n_transaction_id, n_account_id_1);
    PERFORM books.check_bank_transaction_link(n_transaction_id, n_account_id_2);

    SELECT ABS(t.amount)
    INTO v_amount
    FROM bank.transaction AS t
    WHERE t.transaction_id = n_transaction_id;

    IF n_amount_1 + n_amount_2 <> v_amount THEN
        RAISE EXCEPTION 'The split amounts (% + % = %) must add up to the transaction amount %',
            n_amount_1, n_amount_2, n_amount_1 + n_amount_2, v_amount
            USING ERRCODE = '22023';
    END IF;

    DELETE FROM bank.transaction_split
    WHERE transaction_id = n_transaction_id;

    INSERT INTO bank.transaction_split (transaction_id, account_id, amount)
    VALUES
        (n_transaction_id, n_account_id_1, n_amount_1),
        (n_transaction_id, n_account_id_2, n_amount_2);

    -- The split replaces a single link
    UPDATE bank.transaction
    SET manual_account_id = NULL
    WHERE transaction_id = n_transaction_id;

    PERFORM books.insert_gl_entry_from_bank_transaction(n_transaction_id);
END;
$$ LANGUAGE plpgsql;
