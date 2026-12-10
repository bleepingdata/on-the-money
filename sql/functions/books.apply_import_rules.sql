DROP FUNCTION IF EXISTS books.apply_import_rules;

-- ============================================================
-- Function : books.apply_import_rules(int4)
-- ============================================================
-- Purpose  : Runs the import rules again over bank transactions that are already
--            imported: each one is matched to its highest-priority rule (one statement,
--            see bank.match_import_rules) and its ledger entry is reposted where that
--            could have changed. Use it after adding or changing rules.
--            Accounts the user linked by hand are kept.
--            Transactions without a processed date are not in the ledger and are skipped.
--
--            An entry is reposted only when its transaction's matched rule changed, it has no
--            ledger entry, or its rule was changed (bank.import_rule.row_update_date) after the
--            entry was written. Re-posting the rest would write the same entries again, and on
--            a large ledger that is what made this slow. Changes to anything other than rules
--            (an account's type, its ledger account link) are not picked up here: link or
--            re-import the transactions affected.
--
-- Parameters
--   n_bank_account_id  (int4) : Only run for this bank account; NULL (the default) runs for all of them.
--
-- Returns  : int — the number of transactions whose ledger entry was reposted.
--
-- Usage
--   SELECT books.apply_import_rules();
--   SELECT books.apply_import_rules(n_bank_account_id := 3);
--
-- Dependencies
--   Tables    : bank.account, bank.transaction, bank.import_rule, books.general_ledger
--   Functions : bank.match_import_rules, books.insert_gl_entry_from_bank_transaction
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

    -- Oldest first, like an import, so the ledger is posted in date order. The matching runs as part of this query
    -- (its rows are the transactions whose rule changed); the rows it updates are re-read by the posting below
    FOR v_transaction_id IN
        WITH changed AS MATERIALIZED (
            SELECT m.changed_transaction_id FROM bank.match_import_rules(NULL, n_bank_account_id) AS m
        )
        SELECT t.transaction_id
        FROM bank.transaction AS t
        WHERE t.processed_date IS NOT NULL
            AND (n_bank_account_id IS NULL OR t.bank_account_id = n_bank_account_id)
            AND (
                t.transaction_id IN (SELECT c.changed_transaction_id FROM changed AS c)
                -- No entry written since the matched rule last changed
                OR NOT EXISTS (
                    SELECT 1
                    FROM books.general_ledger AS gl
                    WHERE gl.bank_transaction_id = t.transaction_id
                        AND gl.row_creation_date >= COALESCE(
                            (SELECT ir.row_update_date FROM bank.import_rule AS ir
                             WHERE ir.import_rule_id = t.matched_import_rule_id), '-infinity'::timestamp)
                )
            )
        ORDER BY t.processed_date, t.transaction_id
    LOOP
        PERFORM books.insert_gl_entry_from_bank_transaction(v_transaction_id);
        v_count := v_count + 1;
    END LOOP;

    RETURN v_count;
END;
$$ LANGUAGE plpgsql;
