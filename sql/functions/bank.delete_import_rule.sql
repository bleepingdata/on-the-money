DROP FUNCTION IF EXISTS bank.delete_import_rule(int4);
DROP FUNCTION IF EXISTS bank.delete_import_rule(int4, varchar, int4);

-- ============================================================
-- Function : bank.delete_import_rule(int4, varchar, int4)
-- ============================================================
-- Purpose  : Deletes an import rule and its child records (matching criteria and GL
--            matrix). A rule that bank transactions or GL entries still refer to is only
--            deleted when the caller says what happens to those transactions:
--              'rules'   : the remaining import rules decide them again (a transaction no
--                          other rule matches goes to the uncategorised accounts);
--              'account' : each is linked by hand to the given account, like
--                          books.set_bank_transaction_account.
--            Transactions the user already linked or split by hand keep their account in
--            both cases, and transactions without a processed date are not in the ledger.
--            Everything happens in one call, so a failure (for example an account that
--            cannot be used for one of the transactions) deletes and changes nothing.
--
-- Parameters
--   n_import_rule_id        (int4)    : The ID of the import rule to delete.
--   s_existing_transactions (varchar) : NULL (default) refuses to delete a rule that is in use;
--                                       'rules' or 'account' as described above.
--   n_account_id            (int4)    : The account to link the transactions to; required for
--                                       'account', otherwise ignored.
--
-- Returns  : void — no return value. Raises SQLSTATE 55006 (object_in_use) when the rule is in
--            use and s_existing_transactions is NULL.
--
-- Usage
--   PERFORM bank.delete_import_rule(42);
--   PERFORM bank.delete_import_rule(42, 'rules');
--   PERFORM bank.delete_import_rule(42, 'account', 21);
--
-- Dependencies
--   Tables    : bank.import_rule, bank.import_rule_fields_to_match,
--               bank.import_rule_gl_matrix, bank.transaction, bank.transaction_split,
--               books.general_ledger
--   Functions : bank.process_import_rules_for_transaction,
--               books.insert_gl_entry_from_bank_transaction, books.set_bank_transaction_account
-- ============================================================
CREATE OR REPLACE FUNCTION bank.delete_import_rule(
    n_import_rule_id int4,
    s_existing_transactions varchar DEFAULT NULL,
    n_account_id int4 DEFAULT NULL
)
RETURNS void AS $$
DECLARE
    v_transaction_ids int8[];
    v_transaction_id int8;
    v_processed_date date;
    v_amount numeric(16,2);
    v_is_decided_by_hand boolean;
BEGIN
    -- Validate required parameters
    IF n_import_rule_id IS NULL THEN
        RAISE EXCEPTION 'n_import_rule_id must not be NULL';
    END IF;

    IF s_existing_transactions IS NOT NULL AND s_existing_transactions NOT IN ('rules', 'account') THEN
        RAISE EXCEPTION 'Unknown choice for the existing transactions: %', s_existing_transactions
            USING ERRCODE = '22023',
                  HINT = 'Use ''rules'' or ''account''';
    END IF;

    IF s_existing_transactions = 'account' AND n_account_id IS NULL THEN
        RAISE EXCEPTION 'n_account_id is required to link the existing transactions to an account'
            USING ERRCODE = '22023';
    END IF;

    -- Every bank transaction that refers to the rule, directly or through its GL entry
    SELECT array_agg(DISTINCT t.transaction_id)
    INTO v_transaction_ids
    FROM (
        SELECT bt.transaction_id
        FROM bank.transaction AS bt
        WHERE bt.matched_import_rule_id = n_import_rule_id
        UNION
        SELECT gl.bank_transaction_id
        FROM books.general_ledger AS gl
        WHERE gl.matched_import_rule_id = n_import_rule_id
            AND gl.bank_transaction_id IS NOT NULL
    ) AS t;

    IF s_existing_transactions IS NULL AND (
        v_transaction_ids IS NOT NULL
        OR EXISTS (SELECT 1 FROM books.general_ledger AS gl WHERE gl.matched_import_rule_id = n_import_rule_id)
    ) THEN
        -- 55006 (object_in_use) lets callers offer a choice instead of reporting a failure
        RAISE EXCEPTION 'Rule % is used by % bank transactions', n_import_rule_id, COALESCE(cardinality(v_transaction_ids), 0)
            USING ERRCODE = '55006',
                  HINT = 'Choose what happens to those transactions: let the other rules decide them, or link them to an account';
    END IF;

    -- Detach the rule so it can be deleted and is not matched again
    UPDATE bank.transaction
    SET matched_import_rule_id = NULL
    WHERE matched_import_rule_id = n_import_rule_id;

    UPDATE books.general_ledger
    SET matched_import_rule_id = NULL
    WHERE matched_import_rule_id = n_import_rule_id;

    DELETE FROM bank.import_rule_fields_to_match
    WHERE import_rule_id = n_import_rule_id;

    DELETE FROM bank.import_rule_gl_matrix
    WHERE import_rule_id = n_import_rule_id;

    DELETE FROM bank.import_rule
    WHERE import_rule_id = n_import_rule_id;

    FOREACH v_transaction_id IN ARRAY COALESCE(v_transaction_ids, ARRAY[]::int8[])
    LOOP
        SELECT
            bt.processed_date,
            bt.amount,
            bt.manual_account_id IS NOT NULL
                OR EXISTS (SELECT 1 FROM bank.transaction_split AS s WHERE s.transaction_id = bt.transaction_id)
        INTO v_processed_date, v_amount, v_is_decided_by_hand
        FROM bank.transaction AS bt
        WHERE bt.transaction_id = v_transaction_id;

        -- Not in the ledger, or already decided by the user rather than by the rule
        CONTINUE WHEN v_processed_date IS NULL OR v_is_decided_by_hand;

        IF s_existing_transactions = 'account' AND v_amount <> 0 THEN
            PERFORM books.set_bank_transaction_account(v_transaction_id, n_account_id);
        ELSE
            PERFORM bank.process_import_rules_for_transaction(v_transaction_id);
            PERFORM books.insert_gl_entry_from_bank_transaction(v_transaction_id);
        END IF;
    END LOOP;
END;
$$ LANGUAGE plpgsql;
