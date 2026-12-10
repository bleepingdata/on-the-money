DROP FUNCTION IF EXISTS bank.process_import_rules_for_transaction(int8);

-- ============================================================
-- Function : bank.process_import_rules_for_transaction(int8)
-- ============================================================
-- Purpose  : Matches one bank transaction to its highest-priority import rule and updates its
--            matched_import_rule_id (see bank.match_import_rules for how a rule matches). Use it when a single
--            transaction is reposted; use bank.match_import_rules for many, which does them in one statement.
--
-- Parameters
--   n_transaction_id  (int8) : The transaction_id of the bank transaction to process.
--
-- Returns  : void — no return value.
--
-- Usage
--   PERFORM bank.process_import_rules_for_transaction(12345);
--
-- Dependencies
--   Functions : bank.match_import_rules
-- ============================================================
CREATE OR REPLACE FUNCTION bank.process_import_rules_for_transaction (n_transaction_id int8)
RETURNS void AS $$
BEGIN
    PERFORM bank.match_import_rules(ARRAY[n_transaction_id]::int8[]);
END;
$$ LANGUAGE plpgsql;
