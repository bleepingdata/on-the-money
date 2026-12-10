DROP FUNCTION IF EXISTS bank.is_posted_uncategorised;

-- ============================================================
-- Function : bank.is_posted_uncategorised(int8)
-- ============================================================
-- Purpose  : Tells whether a bank transaction's ledger entry has the 'uncategorised debit' or
--            'uncategorised credit' account on its non-bank side, which is where a transaction
--            that no import rule matched and the user has not linked waits. Used to decide which
--            transactions a transfer link may move to Cash in Transit (bank.link_transfer_transactions).
--
-- Parameters
--   n_transaction_id  (int8) : The bank transaction.
--
-- Returns  : boolean — TRUE when posted to an uncategorised account; FALSE when it is not or is
--            not in the ledger.
--
-- Usage
--   SELECT bank.is_posted_uncategorised(12345);
--
-- Dependencies
--   Tables    : books.general_ledger, books.account
-- ============================================================
CREATE OR REPLACE FUNCTION bank.is_posted_uncategorised ( n_transaction_id int8 )
RETURNS boolean AS $$
BEGIN
    -- The bank side of an entry carries the bank account id; the other side is where the money was categorised
    RETURN EXISTS (
        SELECT 1
        FROM books.general_ledger AS gl
            INNER JOIN books.account AS a
                ON a.account_id = gl.account_id
                AND a.description IN ('uncategorised debit', 'uncategorised credit')
        WHERE gl.bank_transaction_id = n_transaction_id
            AND gl.bank_account_id IS NULL
    );
END;
$$ LANGUAGE plpgsql STABLE;
