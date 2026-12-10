DROP FUNCTION IF EXISTS bank.match_import_rules(int8[], int4);

-- ============================================================
-- Function : bank.match_import_rules(int8[], int4)
-- ============================================================
-- Purpose  : Matches bank transactions to their highest-priority import rule in one statement and stores the
--            result in bank.transaction.matched_import_rule_id, writing only the rows whose rule changed.
--            This is the single place that knows how a rule matches; bank.process_import_rules_for_transaction
--            (one transaction) and books.apply_import_rules (many) both use it.
--
--            A rule applies when the transaction's processed date is within the rule's dates (so a transaction
--            the bank has not processed is never matched or changed) and:
--              - the rule has a wildcard field, and any of details, particulars, code, reference, ofx_name or
--                ofx_memo matches it (ILIKE; no other field is used), or
--              - the rule has no wildcard field, and every filled field matches (the bank account exactly, the
--                type exactly, the text fields with ILIKE). A field left empty matches anything.
--            The rule's is_deposit, when not NULL, must agree with the sign of the amount.
--            The winner has the highest priority, then the earliest start date, then the oldest, then the lowest
--            id. A transaction no rule matches gets NULL (posted as uncategorised), including one that a rule
--            matched before but no longer does.
--
-- Parameters
--   n_transaction_ids  (int8[]) : Only these transactions; NULL (the default) means all of them.
--   n_bank_account_id  (int4)   : Only this bank account's transactions; NULL (the default) means all of them.
--
-- Returns  : TABLE (changed_transaction_id int8) — the transactions whose matched rule was changed (or set for
--            the first time); transactions that already had the right rule are not touched or returned.
--
-- Usage
--   SELECT * FROM bank.match_import_rules();
--   SELECT * FROM bank.match_import_rules(n_bank_account_id := 3);
--   SELECT * FROM bank.match_import_rules(ARRAY[12345]::int8[]);
--
-- Dependencies
--   Tables    : bank.transaction, bank.import_rule, bank.import_rule_fields_to_match
-- ============================================================
CREATE OR REPLACE FUNCTION bank.match_import_rules (
    n_transaction_ids int8[] DEFAULT NULL,
    n_bank_account_id int4 DEFAULT NULL
)
RETURNS TABLE (changed_transaction_id int8) AS $$
BEGIN
    RETURN QUERY
    WITH matches AS (
        SELECT
            t.transaction_id AS matched_transaction_id,
            (
                SELECT ir.import_rule_id
                FROM bank.import_rule AS ir
                    INNER JOIN bank.import_rule_fields_to_match AS irf ON irf.import_rule_id = ir.import_rule_id
                WHERE ir.start_date <= t.processed_date
                    AND ir.end_date >= t.processed_date
                    AND (irf.is_deposit IS NULL
                        OR (irf.is_deposit IS TRUE AND t.amount > 0 OR irf.is_deposit IS FALSE AND t.amount < 0))
                    AND (
                        (irf.wildcard_field IS NOT NULL
                            AND (t.details ILIKE irf.wildcard_field
                                OR t.particulars ILIKE irf.wildcard_field
                                OR t.code ILIKE irf.wildcard_field
                                OR t.reference ILIKE irf.wildcard_field
                                OR t.ofx_name ILIKE irf.wildcard_field
                                OR t.ofx_memo ILIKE irf.wildcard_field))
                        OR (irf.wildcard_field IS NULL
                            AND (t.bank_account_id = irf.bank_account_id OR irf.bank_account_id IS NULL)
                            AND (t.type = irf.type OR irf.type IS NULL)
                            AND (t.details ILIKE irf.details OR irf.details IS NULL)
                            AND (t.particulars ILIKE irf.particulars OR irf.particulars IS NULL)
                            AND (t.code ILIKE irf.code OR irf.code IS NULL)
                            AND (t.reference ILIKE irf.reference OR irf.reference IS NULL)
                            AND (t.ofx_name ILIKE irf.ofx_name OR irf.ofx_name IS NULL)
                            AND (t.ofx_memo ILIKE irf.ofx_memo OR irf.ofx_memo IS NULL))
                    )
                ORDER BY ir.priority DESC, ir.start_date ASC, ir.row_creation_date ASC, ir.import_rule_id ASC
                LIMIT 1
            ) AS matched_rule_id
        FROM bank.transaction AS t
        -- A transaction the bank has not processed has no date to match rules on and is not in the ledger
        WHERE t.processed_date IS NOT NULL
            AND (n_transaction_ids IS NULL OR t.transaction_id = ANY (n_transaction_ids))
            AND (n_bank_account_id IS NULL OR t.bank_account_id = n_bank_account_id)
    ),
    changed AS (
        UPDATE bank.transaction AS t
        SET matched_import_rule_id = m.matched_rule_id
        FROM matches AS m
        WHERE t.transaction_id = m.matched_transaction_id
            AND t.matched_import_rule_id IS DISTINCT FROM m.matched_rule_id
        RETURNING t.transaction_id AS updated_transaction_id
    )
    SELECT c.updated_transaction_id FROM changed AS c;
END;
$$ LANGUAGE plpgsql;
