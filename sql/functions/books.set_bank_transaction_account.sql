DROP FUNCTION IF EXISTS books.set_bank_transaction_account;

-- ============================================================
-- Function : books.set_bank_transaction_account(int8, int4)
-- ============================================================
-- Purpose  : Links a bank transaction by hand to an account and reposts its general ledger
--            entry, so the money no longer sits in the uncategorised accounts. A deposit can
--            be linked to a revenue account and a withdrawal to an expense account (a deposit can
--            also go to an expense account, to reduce it); either can
--            instead be linked to an asset account (Cash in Transit for a transfer between the
--            user's own bank accounts, or an asset such as Shares for the purchase or sale of
--            it) or to a liability account (a withdrawal pays a loan down, a deposit draws it
--            down); see books.check_bank_transaction_link. The link is stored on
--            bank.transaction, and import rules do not replace it afterwards. Any split of the
--            transaction (books.set_bank_transaction_split) is replaced.
--            Passing NULL removes the link and any split, and reposts the entry from the
--            import rules.
--
-- Parameters
--   n_transaction_id  (int8) : The bank transaction to link.
--   n_account_id      (int4) : The account to link; NULL to go back to the import rules.
--
-- Returns  : void
--
-- Usage
--   PERFORM books.set_bank_transaction_account(12345, 42);
--   PERFORM books.set_bank_transaction_account(12345, NULL);
--
-- Dependencies
--   Tables    : bank.transaction, bank.transaction_split
--   Functions : books.check_bank_transaction_link, books.insert_gl_entry_from_bank_transaction
-- ============================================================
CREATE OR REPLACE FUNCTION books.set_bank_transaction_account (
    n_transaction_id int8,
    n_account_id int4
)
RETURNS void AS $$
BEGIN
    -- Raises when the transaction or the account cannot be used
    PERFORM books.check_bank_transaction_link(n_transaction_id, n_account_id);

    DELETE FROM bank.transaction_split
    WHERE transaction_id = n_transaction_id;

    UPDATE bank.transaction
    SET manual_account_id = n_account_id
    WHERE transaction_id = n_transaction_id;

    -- Reposting reads the split and manual_account_id, or the import rules when neither is set
    PERFORM books.insert_gl_entry_from_bank_transaction(n_transaction_id);
END;
$$ LANGUAGE plpgsql;
