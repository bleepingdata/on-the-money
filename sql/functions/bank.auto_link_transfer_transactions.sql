DROP FUNCTION IF EXISTS bank.auto_link_transfer_transactions;

-- ============================================================
-- Function : bank.auto_link_transfer_transactions()
-- ============================================================
-- Purpose  : Links the transfers between the user's own bank accounts that can be matched without
--            guessing, and posts them to Cash in Transit. Two unlinked transactions are linked (see
--            bank.link_transfer_transactions) when they are the only match for each other: different
--            bank accounts, the same amount with opposite signs, within 3 days, and either at least one
--            of the two posted to Cash in Transit or both uncategorised. The uncategorised side of a
--            linked pair is moved to Cash in Transit, so a deposit and withdrawal that nothing
--            categorised, or only one side of which a transfer rule caught, end up as a transfer. A side
--            posted to any other account is left as it is.
--            Same-day matches are made first, then ones a day apart, and so on, so two transfers of
--            the same amount on different days pair up with the nearest dates. Transactions with
--            more than one possible match are left for the user to link by hand. Existing links are
--            never changed. A pair that the ledger refuses to post is skipped and left unlinked.
--
-- Parameters
--   None
--
-- Returns  : TABLE
--              linked_count  int : The number of pairs linked.
--              posted_count  int : The number of transactions moved to Cash in Transit.
--
-- Raises   : object_not_in_prerequisite_state (55000) when no Cash in Transit account is chosen.
--
-- Usage
--   SELECT linked_count, posted_count FROM bank.auto_link_transfer_transactions();
--
-- Dependencies
--   Tables    : bank.transaction, bank.transfer_link, books.account, books.general_ledger, books.system_account
--   Functions : bank.link_transfer_transactions (the same eligibility rule), books.get_system_account_id
-- ============================================================
CREATE OR REPLACE FUNCTION bank.auto_link_transfer_transactions ()
RETURNS TABLE (
    linked_count int,
    posted_count int
) AS $$
DECLARE
    c_max_days constant int := 3;
    v_day int;
    v_pair record;
    v_linked int := 0;
    v_posted int := 0;
BEGIN
    -- Raises when no Cash in Transit account is chosen, because no pair could be linked
    PERFORM books.get_system_account_id('cash_in_transit');

    FOR v_day IN 0..c_max_days LOOP
        -- Each transaction's possible partners at this distance, counted from both sides; a pair is linked
        -- only when each is the other's single match. id_1 < id_2 takes each pair once. A pair needs one of its
        -- two transactions posted to Cash in Transit, or both uncategorised: the same rule as
        -- bank.link_transfer_transactions.
        FOR v_pair IN
            WITH on_cash_in_transit AS (
                SELECT DISTINCT gl.bank_transaction_id
                FROM books.general_ledger AS gl
                    INNER JOIN books.system_account AS sa
                        ON sa.account_id = gl.account_id AND sa.system_account_role = 'cash_in_transit'
                WHERE gl.bank_account_id IS NULL
                    AND gl.bank_transaction_id IS NOT NULL
            ),
            on_uncategorised AS (
                SELECT DISTINCT gl.bank_transaction_id
                FROM books.general_ledger AS gl
                    INNER JOIN books.account AS a
                        ON a.account_id = gl.account_id
                        AND a.description IN ('uncategorised debit', 'uncategorised credit')
                WHERE gl.bank_account_id IS NULL
                    AND gl.bank_transaction_id IS NOT NULL
            ),
            candidates AS (
                SELECT
                    t1.transaction_id AS id_1,
                    t2.transaction_id AS id_2
                FROM bank.transaction AS t1
                    INNER JOIN bank.transaction AS t2
                        ON t2.bank_account_id <> t1.bank_account_id
                        AND t2.amount = -t1.amount
                        AND abs(t2.transaction_date - t1.transaction_date) <= v_day
                WHERE t1.amount <> 0
                    AND (t1.transaction_id IN (SELECT c.bank_transaction_id FROM on_cash_in_transit AS c)
                        OR t2.transaction_id IN (SELECT c.bank_transaction_id FROM on_cash_in_transit AS c)
                        OR (t1.transaction_id IN (SELECT u.bank_transaction_id FROM on_uncategorised AS u)
                            AND t2.transaction_id IN (SELECT u.bank_transaction_id FROM on_uncategorised AS u)))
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
            -- A pair the ledger refuses (for example a bank account whose own ledger account is Cash in Transit)
            -- must not stop the others; the block rolls back that pair's link and postings
            BEGIN
                v_posted := v_posted + bank.link_transfer_transactions(v_pair.id_1, v_pair.id_2, TRUE);
                v_linked := v_linked + 1;
            EXCEPTION WHEN invalid_parameter_value THEN
                RAISE NOTICE 'Transfer pair % and % not linked: %', v_pair.id_1, v_pair.id_2, SQLERRM;
            END;
        END LOOP;
    END LOOP;

    RETURN QUERY SELECT v_linked, v_posted;
END;
$$ LANGUAGE plpgsql;
