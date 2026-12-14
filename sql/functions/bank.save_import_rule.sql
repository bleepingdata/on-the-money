DROP FUNCTION IF EXISTS bank.save_import_rule;

-- ============================================================
-- Function : bank.save_import_rule(varchar, varchar, varchar, int2, int4, date, date, varchar,
--              boolean, varchar, varchar, varchar, varchar, varchar, varchar, varchar, varchar, varchar, varchar)
-- ============================================================
-- Purpose  : Adds an import rule, or replaces all of an existing rule (its type, priority, dates,
--            matching criteria and accounts) when n_import_rule_id is given. It is the single
--            place that knows how each rule type posts, so the rules page (edit), the rules.json
--            default data and the CLI export all agree:
--              expense                    Dr account,         Cr cash account
--              income                     Dr cash account,    Cr account
--              asset-purchase             Dr account,         Cr cash account (withdrawals only)
--              inter-account-transfer-in  Dr cash account,    Cr account (Cash in Transit)
--              inter-account-transfer-out Dr account (Cash in Transit), Cr cash account
--            The cash account is a specific ledger account, or NULL for "any": the built-in Cash
--            placeholder, which posting replaces with the ledger account of whichever bank account the
--            transaction belongs to, so one rule serves every bank account.
--
-- Parameters
--   s_import_rule_type  (varchar) : One of the five types above.
--   s_cash_account      (varchar) : Description of the cash (bank side) account. NULL means any: the ledger
--                                   account of the transaction's own bank account (stored as the Cash placeholder).
--   s_account           (varchar) : Description of the other account. NULL for a transfer rule uses the
--                                   account chosen in Setup > System accounts as Cash in Transit.
--   n_priority          (int2)    : Higher priorities are evaluated first. Defaults to 0.
--   n_import_rule_id    (int4)    : NULL adds a rule; an existing id replaces that rule.
--   d_start_date        (date)    : First date the rule applies; NULL means 1900-01-01.
--   d_end_date          (date)    : Last date the rule applies; NULL means 2099-12-31.
--   s_bank_account ... s_wildcard_field : Matching criteria; NULL means any value. b_is_deposit
--                         NULL means deposits and withdrawals; asset purchases are always withdrawals.
--                         A rule matches by wildcard (s_wildcard_field, one pattern tested against the transaction's
--                         combined text) or by fields (s_details, s_particulars, s_code, s_reference, s_ofx_name and
--                         s_ofx_memo, each tested on its own), not both: giving a wildcard and one of those fields
--                         raises an error. The bank account, type and direction narrow either kind.
--   s_bank_account_type (varchar) : Limits the rule to the bank accounts of one type (bank.account_type: cash, credit
--                         or debt); NULL means every type. It cannot be combined with s_bank_account, which limits
--                         the rule to one account.
--
-- Returns  : int4 — the import_rule_id that was added or replaced.
--
-- Usage
--   SELECT bank.save_import_rule('expense', 'Cash', 'Groceries', 0::int2, s_details := '%COUNTDOWN%', b_is_deposit := false);
--   SELECT bank.save_import_rule('expense', 'Cash', 'Groceries', 5::int2, n_import_rule_id := 42);
--
-- Dependencies
--   Tables    : bank.import_rule, bank.import_rule_type, bank.import_rule_fields_to_match,
--               bank.import_rule_gl_matrix, bank.account, bank.account_type, books.account
--   Functions : books.get_system_account_id
-- ============================================================
CREATE OR REPLACE FUNCTION bank.save_import_rule(
    s_import_rule_type varchar,
    s_cash_account varchar,
    s_account varchar DEFAULT NULL,
    n_priority int2 DEFAULT 0,
    n_import_rule_id int4 DEFAULT NULL,
    d_start_date date DEFAULT NULL,
    d_end_date date DEFAULT NULL,
    s_bank_account varchar DEFAULT NULL,
    b_is_deposit boolean DEFAULT NULL,
    s_type varchar DEFAULT NULL,
    s_other_party_bank_account_number varchar DEFAULT NULL,
    s_details varchar DEFAULT NULL,
    s_particulars varchar DEFAULT NULL,
    s_code varchar DEFAULT NULL,
    s_reference varchar DEFAULT NULL,
    s_ofx_name varchar DEFAULT NULL,
    s_ofx_memo varchar DEFAULT NULL,
    s_wildcard_field varchar DEFAULT NULL,
    s_bank_account_type varchar DEFAULT NULL
)
RETURNS int4 AS $$
DECLARE
    n_type_id int2;
    n_cash_account_id int4;
    n_account_id int4;
    n_bank_account_id int4;
    n_bank_account_type_id int2;
    n_debit_account_id int4;
    n_credit_account_id int4;
    b_effective_is_deposit boolean := b_is_deposit;
    n_saved_rule_id int4 := n_import_rule_id;
BEGIN
    -- Validate required parameters
    IF s_import_rule_type IS NULL OR n_priority IS NULL THEN
        RAISE EXCEPTION 'The rule type and the priority must not be NULL';
    END IF;

    IF s_import_rule_type NOT IN ('expense', 'income', 'asset-purchase',
                                  'inter-account-transfer-in', 'inter-account-transfer-out') THEN
        RAISE EXCEPTION 'Unsupported import rule type: %', s_import_rule_type
            USING HINT = 'Use expense, income, asset-purchase, inter-account-transfer-in or inter-account-transfer-out';
    END IF;

    -- A rule matches by wildcard (one pattern against the transaction's combined search_text) or by fields (each text
    -- field on its own), not both: the text fields of a wildcard rule would never be tested
    IF s_wildcard_field IS NOT NULL AND coalesce(s_details, s_particulars, s_code, s_reference, s_ofx_name, s_ofx_memo) IS NOT NULL THEN
        RAISE EXCEPTION 'A rule cannot match by wildcard and by details, particulars, code, reference, OFX name or OFX memo'
            USING HINT = 'Use the wildcard field alone, or the individual fields without it. The bank account, type and direction can go with either';
    END IF;

    SELECT import_rule_type_id INTO n_type_id FROM bank.import_rule_type WHERE import_rule_type = s_import_rule_type;
    IF n_type_id IS NULL THEN
        RAISE EXCEPTION 'Import rule type % is not in bank.import_rule_type', s_import_rule_type;
    END IF;

    -- No cash account means any: the built-in Cash placeholder that posting swaps for the transaction's bank account
    SELECT account_id INTO n_cash_account_id FROM books.account WHERE description = coalesce(s_cash_account, 'Cash');
    IF n_cash_account_id IS NULL THEN
        RAISE EXCEPTION 'Cash account % cannot be found', coalesce(s_cash_account, 'Cash')
            USING HINT = 'Check that the account exists in books.account';
    END IF;

    IF s_account IS NULL AND s_import_rule_type LIKE 'inter-account-transfer-%' THEN
        n_account_id := books.get_system_account_id('cash_in_transit');
    ELSIF s_account IS NOT NULL THEN
        SELECT account_id INTO n_account_id FROM books.account WHERE description = s_account;
    END IF;
    IF n_account_id IS NULL THEN
        RAISE EXCEPTION 'The account of the % rule (%) cannot be found', s_import_rule_type, coalesce(s_account, 'none given')
            USING HINT = 'Check that the account exists in books.account';
    END IF;

    -- A rule that names a bank account must never silently match every account
    IF s_bank_account IS NOT NULL THEN
        SELECT bank_account_id INTO n_bank_account_id FROM bank.account WHERE description = s_bank_account;
        IF n_bank_account_id IS NULL THEN
            RAISE EXCEPTION 'Bank account % cannot be found', s_bank_account;
        END IF;
    END IF;

    IF s_bank_account_type IS NOT NULL THEN
        IF s_bank_account IS NOT NULL THEN
            RAISE EXCEPTION 'A rule can be limited to one bank account or to one bank account type, not both'
                USING HINT = 'Give either the bank account or the bank account type';
        END IF;
        SELECT bank_account_type_id INTO n_bank_account_type_id FROM bank.account_type WHERE bank_account_type = s_bank_account_type;
        IF n_bank_account_type_id IS NULL THEN
            RAISE EXCEPTION 'Bank account type % cannot be found', s_bank_account_type
                USING HINT = 'Use a bank_account_type from bank.account_type, for example cash, credit or debt';
        END IF;
    END IF;

    IF s_import_rule_type = 'asset-purchase' THEN
        b_effective_is_deposit := FALSE;
    END IF;

    IF s_import_rule_type IN ('income', 'inter-account-transfer-in') THEN
        n_debit_account_id := n_cash_account_id;
        n_credit_account_id := n_account_id;
    ELSE
        n_debit_account_id := n_account_id;
        n_credit_account_id := n_cash_account_id;
    END IF;
    -- A transfer out debits Cash in Transit and credits the cash account, like an expense

    IF n_saved_rule_id IS NULL THEN
        INSERT INTO bank.import_rule (import_rule_type_id, priority, start_date, end_date)
        VALUES (n_type_id, n_priority, coalesce(d_start_date, DATE '1900-01-01'), coalesce(d_end_date, DATE '2099-12-31'))
        RETURNING import_rule_id INTO n_saved_rule_id;
    ELSE
        UPDATE bank.import_rule
        SET import_rule_type_id = n_type_id,
            priority = n_priority,
            start_date = coalesce(d_start_date, DATE '1900-01-01'),
            end_date = coalesce(d_end_date, DATE '2099-12-31'),
            row_update_date = current_timestamp
        WHERE import_rule_id = n_saved_rule_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Import rule % does not exist', n_saved_rule_id USING ERRCODE = 'no_data_found';
        END IF;
    END IF;

    INSERT INTO bank.import_rule_fields_to_match (import_rule_id, bank_account_id, bank_account_type_id, is_deposit, type,
        other_party_bank_account_number, details, particulars, code, reference, ofx_name, ofx_memo, wildcard_field)
    VALUES (n_saved_rule_id, n_bank_account_id, n_bank_account_type_id, b_effective_is_deposit, s_type,
        s_other_party_bank_account_number, s_details, s_particulars, s_code, s_reference, s_ofx_name, s_ofx_memo, s_wildcard_field)
    ON CONFLICT (import_rule_id) DO UPDATE
    SET bank_account_id = EXCLUDED.bank_account_id,
        bank_account_type_id = EXCLUDED.bank_account_type_id,
        is_deposit = EXCLUDED.is_deposit,
        type = EXCLUDED.type,
        other_party_bank_account_number = EXCLUDED.other_party_bank_account_number,
        details = EXCLUDED.details,
        particulars = EXCLUDED.particulars,
        code = EXCLUDED.code,
        reference = EXCLUDED.reference,
        ofx_name = EXCLUDED.ofx_name,
        ofx_memo = EXCLUDED.ofx_memo,
        wildcard_field = EXCLUDED.wildcard_field;

    INSERT INTO bank.import_rule_gl_matrix (import_rule_id, debit_account_id_1, credit_account_id_1)
    VALUES (n_saved_rule_id, n_debit_account_id, n_credit_account_id)
    ON CONFLICT (import_rule_id) DO UPDATE
    SET debit_account_id_1 = EXCLUDED.debit_account_id_1,
        credit_account_id_1 = EXCLUDED.credit_account_id_1,
        debit_account_id_2 = NULL,
        credit_account_id_2 = NULL;

    RETURN n_saved_rule_id;
END;
$$ LANGUAGE plpgsql;
