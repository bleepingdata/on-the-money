DROP FUNCTION IF EXISTS bank.insert_missing_import_rule;

-- ============================================================
-- Function : bank.insert_missing_import_rule(varchar, varchar, varchar, int2, date, date, varchar,
--              boolean, varchar, varchar, varchar, varchar, varchar, varchar, varchar, varchar, varchar, varchar)
-- ============================================================
-- Purpose  : Adds an import rule unless a rule that matches the same transactions already exists.
--            Rules have no name, so "the same rule" means the same matching criteria: the bank
--            account or bank account type, direction, type, other party account number, details, particulars, code,
--            reference, OFX name, OFX memo and wildcard field (NULL equals NULL). An existing rule
--            is never changed, whatever its type, priority or accounts, so this is safe for the
--            rules.json default data, which only ever adds what is missing.
--
-- Parameters : as bank.save_import_rule, without n_import_rule_id.
--
-- Returns  : int4 — the id of the new rule, or NULL when a rule with the same criteria already exists.
--
-- Usage
--   SELECT bank.insert_missing_import_rule('expense', 'Cash', 'Other Expense', (-32766)::int2,
--       s_type := 'Eft-Pos', b_is_deposit := false);
--
-- Dependencies
--   Tables    : bank.import_rule, bank.import_rule_fields_to_match, bank.account, bank.account_type
--   Functions : bank.save_import_rule
-- ============================================================
CREATE OR REPLACE FUNCTION bank.insert_missing_import_rule(
    s_import_rule_type varchar,
    s_cash_account varchar,
    s_account varchar DEFAULT NULL,
    n_priority int2 DEFAULT 0,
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
    n_bank_account_id int4;
    n_bank_account_type_id int2;
    b_effective_is_deposit boolean := b_is_deposit;
BEGIN
    IF s_bank_account IS NOT NULL THEN
        SELECT bank_account_id INTO n_bank_account_id FROM bank.account WHERE description = s_bank_account;
        IF n_bank_account_id IS NULL THEN
            RAISE EXCEPTION 'Bank account % cannot be found', s_bank_account;
        END IF;
    END IF;

    IF s_bank_account_type IS NOT NULL THEN
        SELECT bank_account_type_id INTO n_bank_account_type_id FROM bank.account_type WHERE bank_account_type = s_bank_account_type;
        IF n_bank_account_type_id IS NULL THEN
            RAISE EXCEPTION 'Bank account type % cannot be found', s_bank_account_type;
        END IF;
    END IF;

    -- Asset purchases are always withdrawals (see bank.save_import_rule)
    IF s_import_rule_type = 'asset-purchase' THEN
        b_effective_is_deposit := FALSE;
    END IF;

    IF EXISTS (
        SELECT 1
        FROM bank.import_rule_fields_to_match f
        WHERE f.bank_account_id IS NOT DISTINCT FROM n_bank_account_id
            AND f.bank_account_type_id IS NOT DISTINCT FROM n_bank_account_type_id
            AND f.is_deposit IS NOT DISTINCT FROM b_effective_is_deposit
            AND f.type IS NOT DISTINCT FROM s_type
            AND f.other_party_bank_account_number IS NOT DISTINCT FROM s_other_party_bank_account_number
            AND f.details IS NOT DISTINCT FROM s_details
            AND f.particulars IS NOT DISTINCT FROM s_particulars
            AND f.code IS NOT DISTINCT FROM s_code
            AND f.reference IS NOT DISTINCT FROM s_reference
            AND f.ofx_name IS NOT DISTINCT FROM s_ofx_name
            AND f.ofx_memo IS NOT DISTINCT FROM s_ofx_memo
            AND f.wildcard_field IS NOT DISTINCT FROM s_wildcard_field
    ) THEN
        RETURN NULL;
    END IF;

    RETURN bank.save_import_rule(
        s_import_rule_type := s_import_rule_type, s_cash_account := s_cash_account, s_account := s_account,
        n_priority := n_priority, d_start_date := d_start_date, d_end_date := d_end_date,
        s_bank_account := s_bank_account, b_is_deposit := b_is_deposit, s_type := s_type,
        s_other_party_bank_account_number := s_other_party_bank_account_number, s_details := s_details,
        s_particulars := s_particulars, s_code := s_code, s_reference := s_reference, s_ofx_name := s_ofx_name,
        s_ofx_memo := s_ofx_memo, s_wildcard_field := s_wildcard_field,
        s_bank_account_type := s_bank_account_type);
END;
$$ LANGUAGE plpgsql;
