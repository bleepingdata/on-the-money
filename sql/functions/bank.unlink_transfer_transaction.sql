DROP FUNCTION IF EXISTS bank.unlink_transfer_transaction;

-- ============================================================
-- Function : bank.unlink_transfer_transaction(int8)
-- ============================================================
-- Purpose  : Removes the transfer link of a bank transaction (see bank.link_transfer_transactions),
--            so both transactions are free to be linked again. Nothing happens when the transaction
--            has no link. The ledger is not touched.
--
-- Parameters
--   n_transaction_id  (int8) : Either transaction of the linked pair.
--
-- Returns  : void
--
-- Raises   : no_data_found (P0002) when the transaction does not exist.
--
-- Usage
--   PERFORM bank.unlink_transfer_transaction(12345);
--
-- Dependencies
--   Tables    : bank.transaction, bank.transfer_link
-- ============================================================
CREATE OR REPLACE FUNCTION bank.unlink_transfer_transaction ( n_transaction_id int8 )
RETURNS void AS $$
BEGIN
    IF n_transaction_id IS NULL THEN
        RAISE EXCEPTION 'n_transaction_id must not be NULL'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM bank.transaction AS bt WHERE bt.transaction_id = n_transaction_id) THEN
        RAISE EXCEPTION 'Bank transaction not found: %', n_transaction_id
            USING ERRCODE = 'P0002', HINT = 'Check that the transaction exists in bank.transaction';
    END IF;

    DELETE FROM bank.transfer_link AS tl
    WHERE n_transaction_id IN (tl.transaction_id_1, tl.transaction_id_2);
END;
$$ LANGUAGE plpgsql;
