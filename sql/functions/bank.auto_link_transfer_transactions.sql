DROP FUNCTION IF EXISTS bank.auto_link_transfer_transactions;

-- ============================================================
-- Function : bank.auto_link_transfer_transactions()
-- ============================================================
-- Purpose  : Links the transfers between the user's own bank accounts that can be matched without
--            guessing. Two unlinked transactions are linked (see bank.link_transfer_transactions)
--            when they are the only match for each other: different bank accounts, the same amount
--            with opposite signs, within 3 days. Same-day matches are made first, then ones a day
--            apart, and so on, so two transfers of the same amount on different days pair up with
--            the nearest dates. Transactions with more than one possible match are left for the
--            user to link by hand. Existing links are never changed.
--
-- Parameters
--   None
--
-- Returns  : int — the number of pairs linked.
--
-- Usage
--   SELECT bank.auto_link_transfer_transactions();
--
-- Dependencies
--   Tables    : bank.transaction, bank.transfer_link
--   Functions : bank.link_transfer_transactions
-- ============================================================
CREATE OR REPLACE FUNCTION bank.auto_link_transfer_transactions ()
RETURNS int AS $$
DECLARE
    c_max_days constant int := 3;
    v_day int;
    v_pair record;
    v_linked int := 0;
BEGIN
    FOR v_day IN 0..c_max_days LOOP
        -- Each transaction's possible partners at this distance, counted from both sides; a pair is linked
        -- only when each is the other's single match. id_1 < id_2 takes each pair once.
        FOR v_pair IN
            WITH candidates AS (
                SELECT
                    t1.transaction_id AS id_1,
                    t2.transaction_id AS id_2
                FROM bank.transaction AS t1
                    INNER JOIN bank.transaction AS t2
                        ON t2.bank_account_id <> t1.bank_account_id
                        AND t2.amount = -t1.amount
                        AND abs(t2.transaction_date - t1.transaction_date) <= v_day
                WHERE t1.amount <> 0
                    AND NOT EXISTS (
                        SELECT 1 FROM bank.transfer_link AS tl
                        WHERE t1.transaction_id IN (tl.transaction_id_1, tl.transaction_id_2))
                    AND NOT EXISTS (
                        SELECT 1 FROM bank.transfer_link AS tl
                        WHERE t2.transaction_id IN (tl.transaction_id_1, tl.transaction_id_2))
            ),
            counted AS (
                SELECT
                    c.id_1,
                    c.id_2,
                    count(*) OVER (PARTITION BY c.id_1) AS matches_for_1,
                    count(*) OVER (PARTITION BY c.id_2) AS matches_for_2
                FROM candidates AS c
            )
            SELECT
                n.id_1,
                n.id_2
            FROM counted AS n
            WHERE n.matches_for_1 = 1
                AND n.matches_for_2 = 1
                AND n.id_1 < n.id_2
            ORDER BY n.id_1
        LOOP
            PERFORM bank.link_transfer_transactions(v_pair.id_1, v_pair.id_2, TRUE);
            v_linked := v_linked + 1;
        END LOOP;
    END LOOP;

    RETURN v_linked;
END;
$$ LANGUAGE plpgsql;
