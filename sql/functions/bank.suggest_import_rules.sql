DROP FUNCTION IF EXISTS bank.suggest_import_rules(int, numeric, int);
DROP FUNCTION IF EXISTS bank.suggest_import_rules(int, int);

-- ============================================================
-- Function : bank.suggest_import_rules(int, int)
-- ============================================================
-- Purpose  : Suggests new wildcard import rules from what the user has already done by hand. It looks at the
--            transactions linked to an account by hand (bank.transaction.manual_account_id) that no rule explains
--            (no rule matched them, or the matched rule posts to another account), and finds the words, or pairs or
--            triples of words, in their search_text that always went to the same account.
--
--            A pattern is suggested only when
--              - at least n_min_support of those transactions contain it, all in the same direction (deposit or
--                withdrawal) and linked to the same account, and
--              - it would make no false match: no categorised transaction (by hand or by a rule) in the same
--                direction, in the bank accounts the rule would cover, contains it and went to a different account.
--                A word the user has sent to two accounts is never suggested.
--            A pattern an existing rule already uses as its wildcard, or that the user rejected for that account
--            (bank.rejected_rule_suggestion), is not suggested again, and a longer pattern is dropped when a shorter
--            one inside it is also suggested for the same account.
--
--            The kind of rule follows the account and the direction: a withdrawal to an expense account is an
--            expense rule, to an asset account an asset purchase; a deposit to a revenue or expense account is an
--            income rule. Other accounts (liabilities, Cash in Transit, uncategorised) are not suggested.
--            The scope is the single bank account the transactions were in, else their bank account type when they
--            share one, else all bank accounts.
--
-- Parameters
--   n_min_support  (int) : Fewest manual transactions a pattern must explain, 1 or more. Defaults to 3.
--   n_limit        (int) : Most suggestions to return, 1 to 200. Defaults to 50.
--
-- Returns  : TABLE, most supported first
--              wildcard_pattern         varchar : The words to search for, lower case, without % signs.
--              suggested_kind           varchar : expense, income or asset-purchase.
--              target_account_id        int4    : The account the rule would post to.
--              target_account           varchar : Its description.
--              rule_scope               varchar : account, type or all.
--              scope_bank_account       varchar : The bank account, when the scope is account.
--              scope_bank_account_type  varchar : The bank account type, when the scope is type.
--              support_count            int8    : Manual transactions the pattern explains.
--              new_match_count          int8    : Uncategorised transactions in scope the rule would newly match.
--              example_descriptions     text    : Up to three descriptions of the transactions it came from.
--
-- Usage
--   SELECT * FROM bank.suggest_import_rules();
--   SELECT * FROM bank.suggest_import_rules(5, 20);
--
-- Dependencies
--   Tables    : bank.transaction, bank.account, bank.account_type, bank.import_rule, bank.import_rule_type,
--               bank.import_rule_gl_matrix, bank.import_rule_fields_to_match, bank.rejected_rule_suggestion,
--               books.account, books.account_type
--   Functions : books.get_system_account_id
-- ============================================================
CREATE OR REPLACE FUNCTION bank.suggest_import_rules(
    n_min_support int DEFAULT 3,
    n_limit int DEFAULT 50
)
RETURNS TABLE (
    wildcard_pattern varchar,
    suggested_kind varchar,
    target_account_id int4,
    target_account varchar,
    rule_scope varchar,
    scope_bank_account varchar,
    scope_bank_account_type varchar,
    support_count int8,
    new_match_count int8,
    example_descriptions text
) AS $$
DECLARE
    v_cash_in_transit int4 := books.get_system_account_id('cash_in_transit');
BEGIN
    IF n_min_support IS NULL OR n_min_support < 1 THEN
        RAISE EXCEPTION 'n_min_support must be 1 or more, received: %', n_min_support;
    END IF;
    IF n_limit IS NULL OR n_limit < 1 OR n_limit > 200 THEN
        RAISE EXCEPTION 'n_limit must be between 1 and 200, received: %', n_limit
            USING HINT = 'Ask for fewer suggestions';
    END IF;

    RETURN QUERY
    WITH unexplained AS MATERIALIZED (
        -- Transactions the user linked by hand to an account that no rule explains
        SELECT t.transaction_id, t.bank_account_id, ba.bank_account_type_id, t.amount, t.search_text, t.manual_account_id
        FROM bank.transaction AS t
            INNER JOIN bank.account AS ba ON ba.bank_account_id = t.bank_account_id
        WHERE t.manual_account_id IS NOT NULL
            AND t.processed_date IS NOT NULL
            AND t.amount <> 0
            AND t.search_text <> ''
            AND t.manual_account_id IS DISTINCT FROM v_cash_in_transit
            AND (t.matched_import_rule_id IS NULL
                OR NOT EXISTS (
                    SELECT 1 FROM bank.import_rule_gl_matrix AS m
                    WHERE m.import_rule_id = t.matched_import_rule_id
                        AND t.manual_account_id IN (m.debit_account_id_1, m.credit_account_id_1)))
    ),
    words AS MATERIALIZED (
        -- Words of letters only; a number or anything else breaks a run of words
        SELECT u.transaction_id, w.pos, w.word
        FROM unexplained AS u
            CROSS JOIN LATERAL unnest(string_to_array(u.search_text, ' ')) WITH ORDINALITY AS w(word, pos)
        WHERE w.word ~ '^[a-z][a-z''&-]{2,}$'
    ),
    grams AS MATERIALIZED (
        SELECT w1.transaction_id, w1.word AS gram FROM words AS w1
        UNION
        SELECT w1.transaction_id, w1.word || ' ' || w2.word
        FROM words AS w1 INNER JOIN words AS w2 ON w2.transaction_id = w1.transaction_id AND w2.pos = w1.pos + 1
        UNION
        SELECT w1.transaction_id, w1.word || ' ' || w2.word || ' ' || w3.word
        FROM words AS w1
            INNER JOIN words AS w2 ON w2.transaction_id = w1.transaction_id AND w2.pos = w1.pos + 1
            INNER JOIN words AS w3 ON w3.transaction_id = w1.transaction_id AND w3.pos = w1.pos + 2
    ),
    candidates AS MATERIALIZED (
        SELECT g.gram, u.manual_account_id AS cand_account_id, (u.amount > 0) AS cand_is_deposit,
               count(*) AS cand_support,
               min(u.bank_account_id) AS cand_bank_account_id,
               min(u.bank_account_type_id) AS cand_type_id,
               CASE WHEN count(DISTINCT u.bank_account_id) = 1 THEN 'account'
                    WHEN count(DISTINCT u.bank_account_type_id) = 1 THEN 'type'
                    ELSE 'all' END AS cand_scope
        FROM grams AS g
            INNER JOIN unexplained AS u ON u.transaction_id = g.transaction_id
        GROUP BY g.gram, u.manual_account_id, (u.amount > 0)
        HAVING count(*) >= n_min_support
        ORDER BY count(*) DESC, length(g.gram) DESC
        LIMIT 500
    ),
    safe AS MATERIALIZED (
        SELECT c.*,
               CASE WHEN c.cand_is_deposit THEN
                        CASE WHEN at.account_type IN ('revenue', 'expense') THEN 'income' END
                    ELSE
                        CASE at.account_type WHEN 'expense' THEN 'expense' WHEN 'asset' THEN 'asset-purchase' END
               END AS cand_kind
        FROM candidates AS c
            INNER JOIN books.account AS a ON a.account_id = c.cand_account_id
            INNER JOIN books.account_type AS at ON at.account_type_id = a.account_type_id
        WHERE NOT EXISTS (SELECT 1 FROM bank.import_rule_fields_to_match AS f
                          WHERE lower(f.wildcard_field) = '%' || c.gram || '%')
            AND NOT EXISTS (SELECT 1 FROM bank.rejected_rule_suggestion AS r
                            WHERE r.wildcard_pattern = c.gram AND r.account_id = c.cand_account_id)
            -- No false match: nothing categorised in the rule's scope contains the pattern and went to another account.
            -- Found through the trigram index on search_text
            AND NOT EXISTS (
                SELECT 1
                FROM bank.transaction AS t
                    INNER JOIN bank.account AS tba ON tba.bank_account_id = t.bank_account_id
                    LEFT JOIN bank.import_rule AS ir ON ir.import_rule_id = t.matched_import_rule_id
                    LEFT JOIN bank.import_rule_type AS rt ON rt.import_rule_type_id = ir.import_rule_type_id
                    LEFT JOIN bank.import_rule_gl_matrix AS m ON m.import_rule_id = ir.import_rule_id
                    CROSS JOIN LATERAL (
                        SELECT COALESCE(t.manual_account_id,
                                        CASE WHEN rt.import_rule_type IN ('income', 'inter-account-transfer-in')
                                             THEN m.credit_account_id_1 ELSE m.debit_account_id_1 END) AS other_account_id
                    ) AS x
                WHERE t.search_text LIKE '%' || c.gram || '%'
                    AND t.processed_date IS NOT NULL
                    AND (t.amount > 0) = c.cand_is_deposit
                    AND (c.cand_scope = 'all'
                        OR (c.cand_scope = 'account' AND t.bank_account_id = c.cand_bank_account_id)
                        OR (c.cand_scope = 'type' AND tba.bank_account_type_id = c.cand_type_id))
                    AND x.other_account_id IS NOT NULL
                    AND x.other_account_id <> c.cand_account_id)
    ),
    kept AS (
        -- A shorter pattern inside a longer one, for the same account, already covers it
        SELECT s.*
        FROM safe AS s
        WHERE s.cand_kind IS NOT NULL
            AND NOT EXISTS (
                SELECT 1 FROM safe AS s2
                WHERE s2.cand_account_id = s.cand_account_id AND s2.cand_is_deposit = s.cand_is_deposit
                    AND s2.cand_kind IS NOT NULL AND s2.gram <> s.gram AND position(s2.gram IN s.gram) > 0)
    ),
    shaped AS (
        SELECT k.*
        FROM kept AS k
        ORDER BY k.cand_support DESC, length(k.gram) DESC, k.gram
        LIMIT n_limit
    )
    SELECT sh.gram::varchar,
           sh.cand_kind::varchar,
           sh.cand_account_id,
           a.description::varchar,
           sh.cand_scope::varchar,
           (CASE WHEN sh.cand_scope = 'account' THEN (SELECT b.description FROM bank.account AS b WHERE b.bank_account_id = sh.cand_bank_account_id) END)::varchar,
           (CASE WHEN sh.cand_scope = 'type' THEN (SELECT bt.bank_account_type FROM bank.account_type AS bt WHERE bt.bank_account_type_id = sh.cand_type_id) END)::varchar,
           sh.cand_support::int8,
           (SELECT count(*)
            FROM bank.transaction AS t
                INNER JOIN bank.account AS ba ON ba.bank_account_id = t.bank_account_id
            WHERE t.search_text LIKE '%' || sh.gram || '%'
                AND t.processed_date IS NOT NULL
                AND t.manual_account_id IS NULL
                AND t.matched_import_rule_id IS NULL
                AND (t.amount > 0) = sh.cand_is_deposit
                AND (sh.cand_scope = 'all'
                    OR (sh.cand_scope = 'account' AND t.bank_account_id = sh.cand_bank_account_id)
                    OR (sh.cand_scope = 'type' AND ba.bank_account_type_id = sh.cand_type_id)))::int8,
           (SELECT string_agg(e.search_text, ' | ')
            FROM (SELECT DISTINCT u.search_text
                  FROM unexplained AS u
                      INNER JOIN grams AS g ON g.transaction_id = u.transaction_id
                  WHERE g.gram = sh.gram AND u.manual_account_id = sh.cand_account_id
                  ORDER BY u.search_text
                  LIMIT 3) AS e)
    FROM shaped AS sh
        INNER JOIN books.account AS a ON a.account_id = sh.cand_account_id
    ORDER BY sh.cand_support DESC, length(sh.gram) DESC, sh.gram;
END;
$$ LANGUAGE plpgsql;
