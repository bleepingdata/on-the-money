DROP FUNCTION IF EXISTS books.check_bank_transaction_link;

-- ============================================================
-- Function : books.check_bank_transaction_link(int8, int4)
-- ============================================================
-- Purpose  : Checks that a bank transaction can be posted by hand to an account on the
--            non-bank side of its ledger entry, and raises an exception when it cannot.
--            Shared by books.set_bank_transaction_account and books.set_bank_transaction_split.
--            The transaction must exist, be processed (only processed transactions are in the
--            ledger) and, when an account is given, have a non-zero amount. A deposit can go to
--            a revenue account and a withdrawal to an expense account; an expense account also
--            takes a deposit, which reduces the expense (a friend paying back their share of
--            something you bought). Either can go to an
--            asset account (Cash in Transit for a transfer between the user's own bank
--            accounts, or an asset such as Shares for a purchase or sale) or to a liability
--            account (a withdrawal pays a loan down, a deposit draws it down). The bank
--            account's own ledger account is refused, because the entry would cancel itself out.
--
-- Parameters
--   n_transaction_id  (int8) : The bank transaction to check.
--   n_account_id      (int4) : The account to post to; NULL to check the transaction only.
--
-- Returns  : void
--
-- Usage
--   PERFORM books.check_bank_transaction_link(12345, 42);
--
-- Dependencies
--   Tables    : bank.transaction, books.account, books.account_type, bank.bank_account_gl_account_link
-- ============================================================
CREATE OR REPLACE FUNCTION books.check_bank_transaction_link (
    n_transaction_id int8,
    n_account_id int4 DEFAULT NULL
)
RETURNS void AS $$
DECLARE
    v_amount numeric(16,2);
    v_processed_date date;
    v_account_type varchar(50);
    v_account_description varchar(50);
    v_expected_type varchar(50);
    v_bank_account_id int4;
BEGIN
    -- Validate required parameters
    IF n_transaction_id IS NULL THEN
        RAISE EXCEPTION 'n_transaction_id must not be NULL';
    END IF;

    SELECT t.amount, t.processed_date, t.bank_account_id
    INTO v_amount, v_processed_date, v_bank_account_id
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

    IF n_account_id IS NULL THEN
        RETURN;
    END IF;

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
    -- Assets and liabilities take either direction: a transfer (Cash in Transit) leaves one bank account and
    -- arrives in another, an asset is bought with a withdrawal and sold for a deposit, and a loan is paid
    -- down with a withdrawal and drawn down with a deposit. A deposit can also reduce an expense (a friend
    -- paying back their share of the shopping), so an expense account takes either direction too.
    IF v_account_type IS DISTINCT FROM v_expected_type AND v_account_type NOT IN ('asset', 'liability', 'expense') THEN
        RAISE EXCEPTION 'Transaction % is a % so it can only be linked to an account of type %, asset or liability, but account % is %',
            n_transaction_id, CASE WHEN v_amount > 0 THEN 'deposit' ELSE 'withdrawal' END,
            v_expected_type, n_account_id, v_account_type
            USING ERRCODE = '22023',
                  HINT = 'Choose an account of the expected type';
    END IF;

    -- The bank side of the entry is the bank account's own ledger account, so linking it there nets to nothing
    IF EXISTS (
        SELECT 1
        FROM bank.bank_account_gl_account_link AS l
        WHERE l.bank_account_id = v_bank_account_id
            AND l.account_id = n_account_id
    ) THEN
        RAISE EXCEPTION 'Transaction % already posts to account % (%), so it cannot be linked to it',
            n_transaction_id, n_account_id, v_account_description
            USING ERRCODE = '22023',
                  HINT = 'Choose the account on the other side of the transaction';
    END IF;
END;
$$ LANGUAGE plpgsql;
