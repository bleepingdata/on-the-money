-- ============================================================
-- Migration : post the uncategorised side of existing transfer links to Cash in Transit
-- ============================================================
-- Purpose   : Before bank.link_transfer_transactions posted the uncategorised side of a pair to
--             Cash in Transit, a link left the ledger alone. A pair linked then (one side on Cash
--             in Transit through a transfer rule, the other still on Uncategorised money in/out)
--             keeps that other side uncategorised, and Cash in Transit does not return to zero.
--             Link matching transfers never revisits an existing link, so this one-off script
--             links each such side by hand to Cash in Transit, as a new link would.
--
-- Run it ONCE against each existing database AFTER deploy.ps1 (it uses bank.is_posted_uncategorised
-- and books.set_bank_transaction_account), e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\13_post_linked_transfer_sides.sql
-- It is not run by deploy.ps1, because deploy never changes existing rows.
-- Re-running is safe: once a side is on Cash in Transit it is no longer uncategorised, and on a new
-- database there are no links so nothing changes. A side the ledger refuses (for example a bank
-- account whose own ledger account is Cash in Transit) is reported and left as it is.
-- ============================================================

DO $$
DECLARE
    v_cash_in_transit_id int := books.get_system_account_id('cash_in_transit');
    v_side record;
    v_posted int := 0;
BEGIN
    FOR v_side IN
        SELECT s.transaction_id
        FROM bank.transfer_link AS tl
            CROSS JOIN LATERAL (VALUES (tl.transaction_id_1), (tl.transaction_id_2)) AS s(transaction_id)
        WHERE bank.is_posted_uncategorised(s.transaction_id)
        ORDER BY s.transaction_id
    LOOP
        BEGIN
            PERFORM books.set_bank_transaction_account(v_side.transaction_id, v_cash_in_transit_id);
            v_posted := v_posted + 1;
        EXCEPTION WHEN invalid_parameter_value THEN
            RAISE NOTICE 'Transaction % left uncategorised: %', v_side.transaction_id, SQLERRM;
        END;
    END LOOP;

    RAISE NOTICE '% linked transactions moved to Cash in Transit', v_posted;
END;
$$;
