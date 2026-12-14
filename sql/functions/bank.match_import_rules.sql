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
--              - the rule has a wildcard field, and the transaction's search_text matches it (LIKE against the
--                lower-cased pattern), and the rule's bank account, bank account type and type, when filled, match. search_text is
--                one string holding details, particulars, code, reference,
--                OFX name and OFX memo joined by spaces, with bank account numbers and runs of six or more digits
--                taken out (see sql/tables/12_bank.transaction.sql), so a wildcard cannot match those numbers and
--                needs its own % at either end to match part of the text; or
--              - the rule has no wildcard field, and every filled field matches (the bank account and its type exactly, the
--                type exactly, the text fields each with ILIKE). A field left empty matches anything.
--            The rule's is_deposit, when not NULL, must agree with the sign of the amount.
--            The winner has the highest priority, then the earliest start date, then the oldest, then the lowest
--            id. A transaction no rule matches gets NULL (posted as uncategorised), including one that a rule
--            matched before but no longer does.
--
--            Speed: a wildcard rule finds its transactions through the trigram index on search_text (pg_trgm) instead
--            of every transaction testing every rule, so the work grows with the rules that match, not with
--            rules x transactions. Without the index the result is the same, only slower.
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
--   Tables    : bank.transaction, bank.account, bank.import_rule, bank.import_rule_fields_to_match
-- ============================================================
CREATE OR REPLACE FUNCTION bank.match_import_rules (
    n_transaction_ids int8[] DEFAULT NULL,
    n_bank_account_id int4 DEFAULT NULL
)
RETURNS TABLE (changed_transaction_id int8) AS $$
BEGIN
    RETURN QUERY
    WITH scope AS NOT MATERIALIZED (
        -- A transaction the bank has not processed has no date to match rules on and is not in the ledger
        SELECT t.transaction_id, t.bank_account_id, t.processed_date, t.amount, t.type, t.details, t.particulars,
               t.code, t.reference, t.ofx_name, t.ofx_memo, t.search_text, t.matched_import_rule_id,
               ba.bank_account_type_id
        FROM bank.transaction AS t
            INNER JOIN bank.account AS ba ON ba.bank_account_id = t.bank_account_id
        WHERE t.processed_date IS NOT NULL
            AND (n_transaction_ids IS NULL OR t.transaction_id = ANY (n_transaction_ids))
            AND (n_bank_account_id IS NULL OR t.bank_account_id = n_bank_account_id)
    ),
    rules AS MATERIALIZED (
        SELECT ir.import_rule_id, ir.priority, ir.start_date, ir.end_date, ir.row_creation_date,
               irf.is_deposit, irf.bank_account_id, irf.bank_account_type_id, irf.type, irf.details, irf.particulars, irf.code, irf.reference,
               irf.ofx_name, irf.ofx_memo, irf.wildcard_field, lower(irf.wildcard_field) AS wildcard_pattern
        FROM bank.import_rule AS ir
            INNER JOIN bank.import_rule_fields_to_match AS irf ON irf.import_rule_id = ir.import_rule_id
        WHERE irf.wildcard_field IS NOT NULL
    ),
    field_rules AS MATERIALIZED (
        SELECT ir.import_rule_id, ir.priority, ir.start_date, ir.end_date, ir.row_creation_date,
               irf.is_deposit, irf.bank_account_id, irf.bank_account_type_id, irf.type, irf.details, irf.particulars, irf.code, irf.reference,
               irf.ofx_name, irf.ofx_memo
        FROM bank.import_rule AS ir
            INNER JOIN bank.import_rule_fields_to_match AS irf ON irf.import_rule_id = ir.import_rule_id
        WHERE irf.wildcard_field IS NULL
    ),
    pairs AS (
        -- Wildcard rules: only the combined search_text is tested, which the trigram index answers. The bank account
        -- and type still narrow it
        SELECT s.transaction_id, r.import_rule_id, r.priority, r.start_date, r.row_creation_date
        FROM rules AS r
            INNER JOIN scope AS s ON s.search_text LIKE r.wildcard_pattern
        WHERE s.processed_date BETWEEN r.start_date AND r.end_date
            AND (r.is_deposit IS NULL OR (r.is_deposit AND s.amount > 0) OR (NOT r.is_deposit AND s.amount < 0))
            AND (s.bank_account_id = r.bank_account_id OR r.bank_account_id IS NULL)
            AND (s.bank_account_type_id = r.bank_account_type_id OR r.bank_account_type_id IS NULL)
            AND (s.type = r.type OR r.type IS NULL)
        UNION ALL
        -- Rules on fixed fields: every filled field must match; an empty one matches anything
        SELECT s.transaction_id, r.import_rule_id, r.priority, r.start_date, r.row_creation_date
        FROM field_rules AS r
            INNER JOIN scope AS s ON s.processed_date BETWEEN r.start_date AND r.end_date
        WHERE (r.is_deposit IS NULL OR (r.is_deposit AND s.amount > 0) OR (NOT r.is_deposit AND s.amount < 0))
            AND (s.bank_account_id = r.bank_account_id OR r.bank_account_id IS NULL)
            AND (s.bank_account_type_id = r.bank_account_type_id OR r.bank_account_type_id IS NULL)
            AND (s.type = r.type OR r.type IS NULL)
            AND (s.details ILIKE r.details OR r.details IS NULL)
            AND (s.particulars ILIKE r.particulars OR r.particulars IS NULL)
            AND (s.code ILIKE r.code OR r.code IS NULL)
            AND (s.reference ILIKE r.reference OR r.reference IS NULL)
            AND (s.ofx_name ILIKE r.ofx_name OR r.ofx_name IS NULL)
            AND (s.ofx_memo ILIKE r.ofx_memo OR r.ofx_memo IS NULL)
    ),
    winners AS (
        SELECT DISTINCT ON (p.transaction_id) p.transaction_id, p.import_rule_id
        FROM pairs AS p
        ORDER BY p.transaction_id, p.priority DESC, p.start_date ASC, p.row_creation_date ASC, p.import_rule_id ASC
    ),
    matches AS (
        SELECT s.transaction_id AS matched_transaction_id, w.import_rule_id AS matched_rule_id
        FROM scope AS s
            LEFT JOIN winners AS w ON w.transaction_id = s.transaction_id
        WHERE s.matched_import_rule_id IS DISTINCT FROM w.import_rule_id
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
