DROP FUNCTION IF EXISTS books.set_bank_transaction_account;

-- ============================================================
-- Function : books.set_bank_transaction_account(int8, int4)
-- ============================================================
-- Purpose  : Links a bank transaction by hand to an income or expense account and
--            reposts its general ledger entry, so the money no longer sits in the
--            uncategorised accounts. A deposit can only be linked to a revenue account
--            and a withdrawal only to an expense account; either can instead be linked
--            to the Cash in Transit account, for a transfer between the user's own
--            bank accounts. The link is stored on
--            bank.transaction, and import rules do not replace it afterwards.
--            Passing NULL removes the link and reposts the entry from the import rules.
--
-- Parameters
--   n_transaction_id  (int8) : The bank transaction to link.
--   n_account_id      (int4) : The revenue (deposit) or expense (withdrawal) account, or the Cash in Transit
--                              account, to link; NULL to go back to the import rules.
--
-- Returns  : void
--
-- Usage
--   PERFORM books.set_bank_transaction_account(12345, 42);
--   PERFORM books.set_bank_transaction_account(12345, NULL);
--
-- Dependencies
--   Tables    : bank.transaction, books.account, books.account_type
--   Functions : books.insert_gl_entry_from_bank_transaction
-- ============================================================
CREATE OR REPLACE FUNCTION books.set_bank_transaction_account (
    n_transaction_id int8,
    n_account_id int4
)
RETURNS void AS $$
DECLARE
    v_amount numeric(16,2);
    v_processed_date date;
    v_account_type varchar(50);
    v_account_description varchar(50);
    v_expected_type varchar(50);
BEGIN
    -- Validate required parameters
    IF n_transaction_id IS NULL THEN
        RAISE EXCEPTION 'n_transaction_id must not be NULL';
    END IF;

    SELECT t.amount, t.processed_date
    INTO v_amount, v_processed_date
    FROM bank.transaction AS t
    WHERE t.transaction_id = n_transaction_id;

    -- ERRCODE P0002 (no_data_found) lets callers tell a missing transaction from other failures
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Bank transaction not found: %', n_transaction_id
            USING ERRCODE = 'P0002',
                  HINT = 'Check that the transaction exists in bank.transaction';
    END IF;

    -- Only transactions with a processed date are posted to the ledger
    IF v_processed_date IS NULL THEN
        RAISE EXCEPTION 'Bank transaction % has no processed date, so it is not in the ledger', n_transaction_id
            USING ERRCODE = '22023',
                  HINT = 'Link it once the bank has processed it and it has been imported again';
    END IF;

    IF n_account_id IS NOT NULL THEN
        IF v_amount = 0 THEN
            RAISE EXCEPTION 'Bank transaction % has a zero amount and cannot be linked to an account', n_transaction_id
                USING ERRCODE = '22023';
        END IF;

        SELECT at.account_type, a.description
        INTO v_account_type, v_account_description
        FROM books.account AS a
            INNER JOIN books.account_type AS at ON a.account_type_id = at.account_type_id
        WHERE a.account_id = n_account_id;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Account not found: %', n_account_id
                USING ERRCODE = 'P0002',
                      HINT = 'Check that the account exists in books.account';
        END IF;

        -- Income arrives as a deposit, expenses leave as a withdrawal
        v_expected_type := CASE WHEN v_amount > 0 THEN 'revenue' ELSE 'expense' END;
        -- Cash in Transit takes either direction: a transfer leaves one bank account and arrives in another
        IF v_account_type IS DISTINCT FROM v_expected_type AND v_account_description IS DISTINCT FROM 'Cash in Transit' THEN
            RAISE EXCEPTION 'Transaction % is a % so it can only be linked to a % account or Cash in Transit, but account % is %',
                n_transaction_id, CASE WHEN v_amount > 0 THEN 'deposit' ELSE 'withdrawal' END,
                v_expected_type, n_account_id, v_account_type
                USING ERRCODE = '22023',
                      HINT = 'Choose an account of the expected type';
        END IF;
    END IF;

    UPDATE bank.transaction
    SET manual_account_id = n_account_id
    WHERE transaction_id = n_transaction_id;

    -- Reposting reads manual_account_id, or the import rules when it is NULL
    PERFORM books.insert_gl_entry_from_bank_transaction(n_transaction_id);
END;
$$ LANGUAGE plpgsql;
