-- ============================================================
-- Migration : sign and order of ANZ mortgage Excel imports
-- ============================================================
-- Purpose   : Repairs transactions already imported from ANZ mortgage Excel files. Two faults:
--             1. ANZ lists a mortgage's balance as the amount owed (positive), but a debt account's balance is
--                negative and a drawdown is a negative amount, so every row of the account page showed a balance
--                difference of twice the balance. New imports store the balance with its sign reversed (see
--                bank.insert_bank_transaction_from_anz_mortgage_excel); step 2 reverses it for existing rows.
--             2. The file's direction (ANZ lists newest first) was read from its balances, and with the sign above
--                the balances of two payments of the same amount in a row looked like an oldest first file. The
--                whole file was then numbered backwards (file_sequence, and so transaction_id) and rows of the same
--                date were put in the wrong order. Step 1 renumbers file_sequence the right way round.
--                transaction_id is not changed (ledger entries refer to it); it is only a last tie-break.
--
-- Run it ONCE against each existing database that has imported an ANZ mortgage Excel file, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\11_mortgage_excel_balance_sign.sql
-- It is not run by deploy.ps1, because deploy never changes existing data. Deploy the new function first.
-- Re-running is safe: an import is only renumbered while its first line is dated after its last, and only has its
-- balances reversed while they still chain with the old sign (each balance equals the previous line's balance minus
-- its amount) rather than the new one (plus its amount).
--
-- Nothing is repaired for an import that has no file_sequence (made before migration 06); import its file again with
-- --overwrite instead.
-- ============================================================

-- Step 1: a file numbered backwards has its first line (file_sequence 1 = oldest) on the latest date
UPDATE bank.transaction AS t
SET file_sequence = r.min_sequence + r.max_sequence - t.file_sequence
FROM (
    SELECT
        s.bank_account_id,
        s.import_identifier,
        MIN(s.file_sequence) AS min_sequence,
        MAX(s.file_sequence) AS max_sequence,
        (ARRAY_AGG(s.transaction_date ORDER BY s.file_sequence ASC))[1] AS first_date,
        (ARRAY_AGG(s.transaction_date ORDER BY s.file_sequence DESC))[1] AS last_date
    FROM bank.transaction AS s
    WHERE s.file_sequence IS NOT NULL
        AND s.import_identifier IN (
            SELECT f.import_identifier FROM bank.import_file AS f WHERE f.file_format = 'anz_mortgage_excel')
    GROUP BY s.bank_account_id, s.import_identifier
) AS r
WHERE t.bank_account_id = r.bank_account_id
    AND t.import_identifier = r.import_identifier
    AND t.file_sequence IS NOT NULL
    AND r.first_date > r.last_date;

-- Step 2: reverse the balances that still chain with the bank's sign
WITH mortgage_lines AS (
    SELECT
        bt.transaction_id,
        bt.import_identifier,
        bt.bank_account_id,
        bt.amount,
        bt.balance,
        LAG(bt.balance) OVER w AS previous_balance
    FROM bank.transaction AS bt
    WHERE bt.import_identifier IN (
            SELECT f.import_identifier FROM bank.import_file AS f WHERE f.file_format = 'anz_mortgage_excel')
        AND bt.balance IS NOT NULL
    WINDOW w AS (PARTITION BY bt.bank_account_id, bt.import_identifier
                 ORDER BY bt.file_sequence NULLS FIRST, bt.transaction_id)
),
old_sign_imports AS (
    SELECT l.bank_account_id, l.import_identifier
    FROM mortgage_lines AS l
    GROUP BY l.bank_account_id, l.import_identifier
    HAVING COUNT(*) FILTER (WHERE l.balance = l.previous_balance - l.amount)
         > COUNT(*) FILTER (WHERE l.balance = l.previous_balance + l.amount)
)
UPDATE bank.transaction AS t
SET balance = t.balance * -1
FROM old_sign_imports AS o
WHERE t.bank_account_id = o.bank_account_id
    AND t.import_identifier = o.import_identifier
    AND t.balance IS NOT NULL;
