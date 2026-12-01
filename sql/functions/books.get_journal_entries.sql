DROP FUNCTION IF EXISTS books.get_journal_entries(int, int);

-- ============================================================
-- Function : books.get_journal_entries(int, int)
-- ============================================================
-- Purpose  : Returns the lines of the manual journal entries (GL type 1), newest
--            entry first. Paged by entry, so every returned entry has all its lines.
--
-- Parameters
--   n_limit   (int) : Maximum number of entries to return, 1 to 200. Defaults to 50.
--   n_offset  (int) : Entries to skip, 0 or more. Defaults to 0.
--
-- Returns  : TABLE, one row per entry line
--              gl_grouping_id       bigint  : Groups the lines of one entry.
--              gl_date              date    : Date of the entry.
--              memo                 varchar : Entry memo, may be NULL.
--              gl_id                bigint  : General ledger row primary key.
--              account_id           int     : Account the line posts to.
--              account_code         varchar : Account code.
--              account_description  varchar : Account description.
--              debit_amount         numeric : Debit amount, 0 when a credit.
--              credit_amount        numeric : Credit amount, 0 when a debit.
--
-- Usage
--   SELECT * FROM books.get_journal_entries();
--   SELECT * FROM books.get_journal_entries(50, 50);
--
-- Dependencies
--   Tables    : books.general_ledger, books.account
-- ============================================================
CREATE OR REPLACE FUNCTION books.get_journal_entries(
    n_limit int DEFAULT 50,
    n_offset int DEFAULT 0
)
RETURNS TABLE (
    gl_grouping_id bigint,
    gl_date date,
    memo varchar,
    gl_id bigint,
    account_id int,
    account_code varchar,
    account_description varchar,
    debit_amount numeric,
    credit_amount numeric
) AS $$
BEGIN
    -- Validate required parameters
    IF n_limit IS NULL OR n_limit < 1 OR n_limit > 200 THEN
        RAISE EXCEPTION 'n_limit must be between 1 and 200, received: %', n_limit
            USING HINT = 'Request smaller pages and use n_offset to read further entries';
    END IF;

    IF n_offset IS NULL OR n_offset < 0 THEN
        RAISE EXCEPTION 'n_offset must be 0 or more, received: %', n_offset;
    END IF;

    RETURN QUERY
    WITH page AS (
        -- Page over entries rather than rows, so an entry is never cut in half
        SELECT
            gl.gl_grouping_id,
            MIN(gl.gl_date) AS gl_date
        FROM books.general_ledger AS gl
        WHERE gl.gl_type_id = 1
        GROUP BY gl.gl_grouping_id
        ORDER BY MIN(gl.gl_date) DESC, gl.gl_grouping_id DESC
        LIMIT n_limit
        OFFSET n_offset
    )
    SELECT
        gl.gl_grouping_id,
        gl.gl_date,
        gl.memo::varchar,
        gl.gl_id,
        gl.account_id,
        btrim(a.account_code)::varchar,
        a.description::varchar,
        gl.debit_amount::numeric,
        gl.credit_amount::numeric
    FROM page AS p
        INNER JOIN books.general_ledger AS gl ON gl.gl_grouping_id = p.gl_grouping_id AND gl.gl_type_id = 1
        INNER JOIN books.account AS a ON gl.account_id = a.account_id
    ORDER BY p.gl_date DESC, p.gl_grouping_id DESC, gl.gl_id;
END;
$$ LANGUAGE plpgsql;
