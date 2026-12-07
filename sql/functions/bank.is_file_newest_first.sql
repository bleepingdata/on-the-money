DROP FUNCTION IF EXISTS bank.is_file_newest_first(numeric[], numeric[]);

-- ============================================================
-- Function : bank.is_file_newest_first(numeric[], numeric[])
-- ============================================================
-- Purpose  : Works out from a bank file's own running balances whether its lines are listed newest first
--            (as ANZ does) or oldest first, so the import can number the lines in the bank's real order.
--            Each line's balance is the balance after that line, so in a newest first file a line's
--            balance minus its amount is the next line's balance, and in an oldest first file the next
--            line's balance minus its amount is this line's balance.
--
-- Parameters
--   n_amounts   (numeric[]) : The amounts of the lines, in file order.
--   n_balances  (numeric[]) : The balances after each line, in file order; NULL elements are allowed.
--                             Must have the same length as n_amounts.
--
-- Returns  : boolean : TRUE when the balances chain newest first, FALSE when they chain oldest first,
--            NULL when they cannot tell (no balances, one line, or both directions fit equally, e.g.
--            when the file has no balance column). Callers then fall back to the dates.
--
-- Usage
--   -- newest first: 90 after paying 10 follows 100 before it
--   SELECT bank.is_file_newest_first(ARRAY[-10, -5]::numeric[], ARRAY[90, 100]::numeric[]);   -- TRUE
--
-- Dependencies
--   None
-- ============================================================
CREATE OR REPLACE FUNCTION bank.is_file_newest_first(
    n_amounts numeric[],
    n_balances numeric[]
)
RETURNS boolean AS $$
DECLARE
    v_newest_first_pairs int;
    v_oldest_first_pairs int;
BEGIN
    IF n_amounts IS NULL OR n_balances IS NULL THEN
        RETURN NULL;
    END IF;

    IF cardinality(n_amounts) <> cardinality(n_balances) THEN
        RAISE EXCEPTION 'n_amounts and n_balances must have the same length, received % and %',
            cardinality(n_amounts), cardinality(n_balances);
    END IF;

    -- Count the neighbouring pairs that chain in each direction
    WITH lines AS (
        SELECT
            l.amount,
            l.balance,
            LEAD(l.amount) OVER (ORDER BY l.position) AS next_amount,
            LEAD(l.balance) OVER (ORDER BY l.position) AS next_balance
        FROM unnest(n_amounts, n_balances) WITH ORDINALITY AS l(amount, balance, position)
    )
    SELECT
        COUNT(*) FILTER (WHERE ln.next_balance = ln.balance - ln.amount),
        COUNT(*) FILTER (WHERE ln.next_balance - ln.next_amount = ln.balance)
    INTO v_newest_first_pairs, v_oldest_first_pairs
    FROM lines AS ln;

    IF v_newest_first_pairs = v_oldest_first_pairs THEN
        RETURN NULL;
    END IF;

    RETURN v_newest_first_pairs > v_oldest_first_pairs;
END;
$$ LANGUAGE plpgsql;
