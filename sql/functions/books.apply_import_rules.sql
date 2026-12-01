DROP FUNCTION IF EXISTS books.apply_import_rules;

-- ============================================================
-- Function : books.apply_import_rules(int4, boolean)
-- ============================================================
-- Purpose  : Runs the import rules again over bank transactions that are already
--            imported: each one is matched to its highest-priority rule and its
--            ledger entry is reposted. Use it after adding or changing rules.
--            Accounts the user linked by hand are kept.
--            Transactions without a processed date are not in the ledger and are skipped.
--
-- Parameters
--   n_bank_account_id  (int4) : Only run for this bank account; NULL (the default) runs for all of them.
--
-- Returns  : int — the number of transactions the rules were run for.
--
-- Usage
--   SELECT books.apply_import_rules();
--   SELECT books.apply_import_rules(n_bank_account_id := 3);
--
-- Dependencies
--   Tables    : bank.account, bank.transaction
--   Functions : bank.process_import_rules_for_transaction, books.insert_gl_entry_from_bank_transaction
-- ============================================================
CREATE OR REPLACE FUNCTION books.apply_import_rules (
    n_bank_account_id int4 DEFAULT NULL
)
RETURNS int AS $$
DECLARE
    v_transaction_id int8;
    v_count int := 0;
BEGIN
    -- Validate parameters
    -- ERRCODE P0002 (no_data_found) lets callers tell a missing account from other failures
    IF n_bank_account_id IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM bank.account AS a WHERE a.bank_account_id = n_bank_account_id) THEN
        RAISE EXCEPTION 'Bank account not found: %', n_bank_account_id
            USING ERRCODE = 'P0002',
                  HINT = 'Check that the account exists in bank.account';
    END IF;

    -- Oldest first, like an import, so the ledger is posted in date order
    FOR v_transaction_id IN
        SELECT t.transaction_id
        FROM bank.transaction AS t
        WHERE t.processed_date IS NOT NULL
            AND (n_bank_account_id IS NULL OR t.bank_account_id = n_bank_account_id)
        ORDER BY t.processed_date, t.transaction_id
    LOOP
        PERFORM bank.process_import_rules_for_transaction(v_transaction_id);
        PERFORM books.insert_gl_entry_from_bank_transaction(v_transaction_id);
        v_count := v_count + 1;
    END LOOP;

    RETURN v_count;
END;
$$ LANGUAGE plpgsql;
