DROP FUNCTION IF EXISTS books.get_gl_date_range();

-- ============================================================
-- Function : books.get_gl_date_range()
-- ============================================================
-- Purpose  : Returns the first and last dates that have general ledger
--            entries, so a report can offer every year and month that has
--            history.
--
-- Parameters
--   None
--
-- Returns  : TABLE
--              first_date  date : Earliest gl_date, NULL when the ledger is empty.
--              last_date   date : Latest gl_date, NULL when the ledger is empty.
--
-- Usage
--   SELECT first_date, last_date FROM books.get_gl_date_range();
--
-- Dependencies
--   Tables    : books.general_ledger
-- ============================================================
CREATE OR REPLACE FUNCTION books.get_gl_date_range()
RETURNS TABLE (
    first_date date,
    last_date date
) AS $$
BEGIN
    RETURN QUERY
    SELECT
        MIN(gl.gl_date),
        MAX(gl.gl_date)
    FROM books.general_ledger AS gl;
END;
$$ LANGUAGE plpgsql;
