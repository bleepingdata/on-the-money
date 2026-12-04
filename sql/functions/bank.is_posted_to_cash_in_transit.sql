DROP FUNCTION IF EXISTS bank.is_posted_to_cash_in_transit;

-- ============================================================
-- Function : bank.is_posted_to_cash_in_transit(int8)
-- ============================================================
-- Purpose  : Tells whether a bank transaction's ledger entry has the Cash in Transit account (the
--            cash_in_transit system account, see books.system_account) on its non-bank side, as a
--            transfer between the user's own bank accounts does. Used to decide which transactions
--            may be linked as the two sides of a transfer (bank.link_transfer_transactions).
--
-- Parameters
--   n_transaction_id  (int8) : The bank transaction.
--
-- Returns  : boolean — TRUE when posted to Cash in Transit; FALSE when it is not, is not in the ledger,
--            or no Cash in Transit account is chosen.
--
-- Usage
--   SELECT bank.is_posted_to_cash_in_transit(12345);
--
-- Dependencies
--   Tables    : books.general_ledger, books.system_account
-- ============================================================
CREATE OR REPLACE FUNCTION bank.is_posted_to_cash_in_transit ( n_transaction_id int8 )
RETURNS boolean AS $$
BEGIN
    -- The bank side of an entry carries the bank account id; the other side is where the money was categorised
    RETURN EXISTS (
        SELECT 1
        FROM books.general_ledger AS gl
            INNER JOIN books.system_account AS sa
                ON sa.account_id = gl.account_id AND sa.system_account_role = 'cash_in_transit'
        WHERE gl.bank_transaction_id = n_transaction_id
            AND gl.bank_account_id IS NULL
    );
END;
$$ LANGUAGE plpgsql STABLE;
