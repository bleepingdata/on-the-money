-- ============================================================
-- Migration : sign of the balance of ANZ mortgage Excel imports
-- ============================================================
-- Purpose   : ANZ lists a mortgage's balance as the amount owed (positive), but a debt account's balance is
--             negative and a drawdown is a negative amount, so every row of the account page showed a balance
--             difference of twice the balance. New imports store the balance with its sign reversed (see
--             bank.insert_bank_transaction_from_anz_mortgage_excel); this reverses it for transactions already
--             imported from mortgage Excel files.
--
-- Run it ONCE against each existing database that has imported an ANZ mortgage Excel file, e.g.
--   psql --host=<host> --port=<port> --username=<user> --dbname=<database> -f sql\migrations\11_mortgage_excel_balance_sign.sql
-- It is not run by deploy.ps1, because deploy never changes existing data.
-- Re-running is safe: an import is only changed when its balances still chain with the old sign (each balance
-- equals the previous line's balance minus its amount), not when they chain with the new one (plus its amount).
-- Deploy the new function (deploy.ps1) before importing more mortgage files.
-- ============================================================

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
SET balance = - t.balance
FROM old_sign_imports AS o
WHERE t.bank_account_id = o.bank_account_id
    AND t.import_identifier = o.import_identifier
    AND t.balance IS NOT NULL;
