DROP FUNCTION IF EXISTS bank.link_transfer_transactions;

-- ============================================================
-- Function : bank.link_transfer_transactions(int8, int8, boolean)
-- ============================================================
-- Purpose  : Ties together the two bank transactions of one transfer between the user's own
--            bank accounts: the withdrawal from one account and the matching deposit in another,
--            and posts them to the Cash in Transit account, so the transfer is in the ledger and
--            Cash in Transit returns to zero.
--            The two transactions must be in different bank accounts, have the same amount with
--            opposite signs (and not zero), be dated within 3 days of each other (the files give
--            dates, not times, so 3 days is the closest to 72 hours), not already be linked to
--            another transaction, and either have at least one of the two already posted to the Cash in
--            Transit account (bank.is_posted_to_cash_in_transit) or have both uncategorised
--            (bank.is_posted_uncategorised). Linking a pair that is already linked to each other
--            does nothing.
--            A side that is uncategorised is then linked by hand to Cash in Transit
--            (books.set_bank_transaction_account), so import rules do not replace it afterwards. A
--            side the user or a rule has posted elsewhere (for example one leg on an expense account)
--            is left as it is, and so is one already on Cash in Transit. Removing the link
--            (bank.unlink_transfer_transaction) leaves the accounts as they are.
--
-- Parameters
--   n_transaction_id         (int8)    : One of the two bank transactions.
--   n_linked_transaction_id  (int8)    : The other one.
--   b_automatic              (boolean) : TRUE when the link is made by bank.auto_link_transfer_transactions;
--                                        FALSE (default) when the user chose it.
--
-- Returns  : int — how many of the two transactions were moved to Cash in Transit (0, 1 or 2).
--
-- Raises   : no_data_found (P0002) when a transaction does not exist; invalid_parameter_value (22023) when
--            the pair breaks one of the rules above, and object_not_in_prerequisite_state (55000) when no
--            Cash in Transit account is chosen. The message names the rule and the HINT says what to do.
--
-- Usage
--   SELECT bank.link_transfer_transactions(12345, 12390);
--
-- Dependencies
--   Tables    : bank.transaction, bank.transfer_link
--   Functions : bank.get_transfer_link_candidates (keep its 3 day limit and its eligibility rule in step),
--               bank.auto_link_transfer_transactions (the same eligibility rule),
--               bank.is_posted_to_cash_in_transit, bank.is_posted_uncategorised,
--               books.get_system_account_id, books.set_bank_transaction_account
-- ============================================================
CREATE OR REPLACE FUNCTION bank.link_transfer_transactions (
    n_transaction_id int8,
    n_linked_transaction_id int8,
    b_automatic boolean = FALSE
)
RETURNS int AS $$
DECLARE
    c_max_days constant int := 3;
    v_first bank.transaction%ROWTYPE;
    v_second bank.transaction%ROWTYPE;
    v_cash_in_transit_id int;
    v_first_in_transit boolean;
    v_second_in_transit boolean;
    v_first_uncategorised boolean;
    v_second_uncategorised boolean;
    v_posted int := 0;
BEGIN
    -- Validate the parameters before reading anything
    IF n_transaction_id IS NULL OR n_linked_transaction_id IS NULL THEN
        RAISE EXCEPTION 'Both transaction ids are required, received: % and %', n_transaction_id, n_linked_transaction_id
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    IF n_transaction_id = n_linked_transaction_id THEN
        RAISE EXCEPTION 'A transaction cannot be linked to itself: %', n_transaction_id
            USING ERRCODE = 'invalid_parameter_value',
                  HINT = 'Choose the matching transaction in the other bank account';
    END IF;

    SELECT * INTO v_first FROM bank.transaction AS bt WHERE bt.transaction_id = n_transaction_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Bank transaction not found: %', n_transaction_id
            USING ERRCODE = 'P0002', HINT = 'Check that the transaction exists in bank.transaction';
    END IF;

    SELECT * INTO v_second FROM bank.transaction AS bt WHERE bt.transaction_id = n_linked_transaction_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Bank transaction not found: %', n_linked_transaction_id
            USING ERRCODE = 'P0002', HINT = 'Check that the transaction exists in bank.transaction';
    END IF;

    -- Already linked to each other: nothing to do
    IF EXISTS (
        SELECT 1 FROM bank.transfer_link AS tl
        WHERE tl.transaction_id_1 = LEAST(n_transaction_id, n_linked_transaction_id)
            AND tl.transaction_id_2 = GREATEST(n_transaction_id, n_linked_transaction_id)
    ) THEN
        RETURN 0;
    END IF;

    IF v_first.bank_account_id = v_second.bank_account_id THEN
        RAISE EXCEPTION 'Transactions % and % are in the same bank account (%); a transfer links two different accounts',
            n_transaction_id, n_linked_transaction_id, v_first.bank_account_id
            USING ERRCODE = 'invalid_parameter_value',
                  HINT = 'Choose the matching transaction in the other bank account';
    END IF;

    IF v_first.amount = 0 OR v_first.amount <> -v_second.amount THEN
        RAISE EXCEPTION 'The amounts must be equal with opposite signs, received % and %', v_first.amount, v_second.amount
            USING ERRCODE = 'invalid_parameter_value',
                  HINT = 'A transfer is a withdrawal of an amount in one account and a deposit of the same amount in the other';
    END IF;

    IF abs(v_first.transaction_date - v_second.transaction_date) > c_max_days THEN
        RAISE EXCEPTION 'The transactions are dated % and %, more than % days apart',
            v_first.transaction_date, v_second.transaction_date, c_max_days
            USING ERRCODE = 'invalid_parameter_value',
                  HINT = 'Only transactions within 3 days of each other can be linked';
    END IF;

    -- One of the two must already be posted to Cash in Transit, or both must be uncategorised, so a link follows
    -- the ledger and is not made between transactions that other accounts already explain. Raises when no Cash in
    -- Transit account is chosen.
    v_cash_in_transit_id := books.get_system_account_id('cash_in_transit');
    v_first_in_transit := bank.is_posted_to_cash_in_transit(n_transaction_id);
    v_second_in_transit := bank.is_posted_to_cash_in_transit(n_linked_transaction_id);
    v_first_uncategorised := bank.is_posted_uncategorised(n_transaction_id);
    v_second_uncategorised := bank.is_posted_uncategorised(n_linked_transaction_id);
    IF NOT (v_first_in_transit OR v_second_in_transit OR (v_first_uncategorised AND v_second_uncategorised)) THEN
        RAISE EXCEPTION 'Neither transaction % nor % is posted to Cash in Transit, and they are not both uncategorised',
            n_transaction_id, n_linked_transaction_id
            USING ERRCODE = 'invalid_parameter_value',
                  HINT = 'Link one of the transactions to the Cash in Transit account first (click its account), then link the pair';
    END IF;

    -- A transaction has one link at most
    IF EXISTS (
        SELECT 1 FROM bank.transfer_link AS tl
        WHERE n_transaction_id IN (tl.transaction_id_1, tl.transaction_id_2)
    ) THEN
        RAISE EXCEPTION 'Transaction % is already linked to another transaction', n_transaction_id
            USING ERRCODE = 'invalid_parameter_value',
                  HINT = 'Remove its existing link first';
    END IF;

    IF EXISTS (
        SELECT 1 FROM bank.transfer_link AS tl
        WHERE n_linked_transaction_id IN (tl.transaction_id_1, tl.transaction_id_2)
    ) THEN
        RAISE EXCEPTION 'Transaction % is already linked to another transaction', n_linked_transaction_id
            USING ERRCODE = 'invalid_parameter_value',
                  HINT = 'Remove its existing link first';
    END IF;

    INSERT INTO bank.transfer_link (transaction_id_1, transaction_id_2, is_automatic)
    VALUES (
        LEAST(n_transaction_id, n_linked_transaction_id),
        GREATEST(n_transaction_id, n_linked_transaction_id),
        COALESCE(b_automatic, FALSE)
    );

    -- Post the uncategorised side(s) to Cash in Transit. Done after the link so a refusal here undoes both.
    IF v_first_uncategorised THEN
        PERFORM books.set_bank_transaction_account(n_transaction_id, v_cash_in_transit_id);
        v_posted := v_posted + 1;
    END IF;

    IF v_second_uncategorised THEN
        PERFORM books.set_bank_transaction_account(n_linked_transaction_id, v_cash_in_transit_id);
        v_posted := v_posted + 1;
    END IF;

    RETURN v_posted;
END;
$$ LANGUAGE plpgsql;
