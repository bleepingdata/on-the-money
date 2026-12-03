DROP FUNCTION IF EXISTS bank.remove_duplicate_bank_transactions;

-- ============================================================
-- Function : bank.remove_duplicate_bank_transactions(int4, int8[], boolean)
-- ============================================================
-- Purpose  : Called by the bank file imports with the bank transactions that the file
--            being imported would duplicate. By default it refuses the import; with
--            b_overwrite it deletes them, their general ledger entries and their
--            manual links and splits, so the import can load them again.
--
-- Parameters
--   n_bank_account_id  (int4)    : The bank account being imported.
--   a_transaction_ids  (int8[])  : bank.transaction ids the file duplicates; NULL or empty is a no-op.
--   b_overwrite        (boolean) : TRUE to delete the duplicates; FALSE (default) to raise an error.
--
-- Returns  : void
--
-- Raises   : unique_violation when duplicates exist and b_overwrite is FALSE. The message says how many
--            and shows a few; the HINT says how to overwrite. The import is rolled back by the caller.
--
-- Usage
--   PERFORM bank.remove_duplicate_bank_transactions(3, ARRAY[407, 408], FALSE);
--
-- Dependencies
--   Tables    : bank.transaction, bank.transaction_split (cascade), books.general_ledger
-- ============================================================
CREATE OR REPLACE FUNCTION bank.remove_duplicate_bank_transactions ( n_bank_account_id int4,
a_transaction_ids int8[],
b_overwrite boolean = FALSE )
RETURNS void AS $$
DECLARE n_count int;
v_examples text;
BEGIN

n_count := COALESCE( cardinality( a_transaction_ids ), 0 );
IF n_count = 0 THEN RETURN; END IF;

IF NOT COALESCE( b_overwrite, FALSE ) THEN
	SELECT
		string_agg( x.example, '; ' ORDER BY x.transaction_date, x.transaction_id ) INTO
			v_examples
		FROM (
			SELECT
				t.transaction_id,
				t.transaction_date,
				to_char( t.transaction_date, 'YYYY-MM-DD' ) || ' ' || t.amount::text || ' ' ||
					COALESCE( t.ofx_name, t.details, '' ) AS example
			FROM
				bank.transaction t
			WHERE
				t.bank_account_id = n_bank_account_id
				AND t.transaction_id = ANY( a_transaction_ids )
			ORDER BY t.transaction_date, t.transaction_id
			LIMIT 3 ) x;

	RAISE EXCEPTION 'Import cancelled: % transaction(s) in this file are already imported for this account (for example %). Nothing was imported.',
		n_count,
		v_examples
		USING ERRCODE = 'unique_violation',
		HINT = 'Import without overwrite only when the file has new transactions. To replace the existing transactions, their ledger entries and any manual links or splits, import again with --overwrite.';
END IF;

-- general ledger rows reference the transactions, so remove them first; the import regenerates them
DELETE FROM
	books.general_ledger gl
		WHERE
			gl.bank_transaction_id = ANY( a_transaction_ids );

DELETE FROM
	bank.transaction t
		WHERE
			t.bank_account_id = n_bank_account_id
			AND t.transaction_id = ANY( a_transaction_ids );
END;

$$ LANGUAGE plpgsql;
