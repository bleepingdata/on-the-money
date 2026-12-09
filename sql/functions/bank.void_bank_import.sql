DROP FUNCTION IF EXISTS bank.void_bank_import;

-- ============================================================
-- Function : bank.void_bank_import(int4, varchar)
-- ============================================================
-- Purpose  : Undoes a bank file import made by mistake (the wrong file or the wrong bank account). The bank
--            transactions that import added, and their general ledger entries, are deleted, together with any
--            manual links, splits and transfer links on them. The import's record in bank.import_file stays, with
--            the file, marked voided with the reason, so there is still evidence of what was loaded and undone.
--            The monthly summary is refreshed. The caller commits, so it can first run this to see the effect and
--            roll back.
--            The bank-derived ledger entries are deleted rather than reversed on purpose: they are generated from
--            the bank file (the rules repost them whenever they run) and are not a separate business event, and a
--            reversal would leave voided transactions in bank.transaction for every balance, view and rule to skip.
--            Only transactions that still carry this import's identifier are removed: any that a later import
--            replaced (overwrite) belong to that later import.
--
-- Parameters
--   n_import_file_id  (int4)    : bank.import_file.import_file_id of the import to void.
--   s_reason          (varchar) : Why it is voided; required.
--
-- Returns  : One row: n_transaction_count, n_gl_row_count, n_split_count, n_manual_link_count and
--            n_transfer_link_count, the numbers of bank transactions, ledger rows, splits, transactions linked to an
--            account by hand and transfer links that were deleted.
--
-- Raises   : invalid_parameter_value when the id or reason is missing or the import is already voided;
--            no_data_found when there is no such import.
--
-- Usage
--   SELECT * FROM bank.void_bank_import(12, 'Imported into the wrong account');
--
-- Dependencies
--   Tables    : bank.import_file, bank.transaction, bank.transaction_split, bank.transfer_link,
--               books.general_ledger
--   Functions : fact_tbl.populate_account_summary_by_month
-- ============================================================
CREATE OR REPLACE FUNCTION bank.void_bank_import ( n_import_file_id int4,
s_reason varchar )
RETURNS TABLE ( n_transaction_count int, n_gl_row_count int, n_split_count int, n_manual_link_count int,
n_transfer_link_count int ) AS $$
DECLARE v_import bank.import_file%ROWTYPE;
a_transaction_ids int8[];
BEGIN

IF n_import_file_id IS NULL THEN
	RAISE EXCEPTION 'n_import_file_id must not be null' USING ERRCODE = 'invalid_parameter_value';
END IF;
IF NULLIF( btrim( s_reason ), '' ) IS NULL THEN
	RAISE EXCEPTION 'A reason is required to void an import'
		USING ERRCODE = 'invalid_parameter_value', HINT = 'For example: imported into the wrong account.';
END IF;

SELECT * INTO v_import FROM bank.import_file f WHERE f.import_file_id = n_import_file_id FOR UPDATE;
IF NOT FOUND THEN
	RAISE EXCEPTION 'Import record not found: %', n_import_file_id USING ERRCODE = 'no_data_found';
END IF;
IF v_import.voided_at IS NOT NULL THEN
	RAISE EXCEPTION 'Import % (%) was already voided on %', n_import_file_id, v_import.file_name,
		to_char( v_import.voided_at, 'YYYY-MM-DD HH24:MI' )
		USING ERRCODE = 'invalid_parameter_value', HINT = 'To load the file again, import it again.';
END IF;

SELECT
	COALESCE( array_agg( t.transaction_id ), ARRAY[]::int8[] ) INTO
		a_transaction_ids
	FROM
		bank.transaction t
	WHERE
		t.import_identifier = v_import.import_identifier
		AND t.bank_account_id = v_import.bank_account_id;

n_transaction_count := cardinality( a_transaction_ids );
SELECT count(*) INTO n_gl_row_count FROM books.general_ledger gl WHERE gl.bank_transaction_id = ANY( a_transaction_ids );
SELECT count(*) INTO n_split_count FROM bank.transaction_split s WHERE s.transaction_id = ANY( a_transaction_ids );
SELECT count(*) INTO n_manual_link_count FROM bank.transaction t
	WHERE t.transaction_id = ANY( a_transaction_ids ) AND t.manual_account_id IS NOT NULL;
SELECT count(*) INTO n_transfer_link_count FROM bank.transfer_link l
	WHERE l.transaction_id_1 = ANY( a_transaction_ids ) OR l.transaction_id_2 = ANY( a_transaction_ids );

-- general ledger rows reference the transactions, so they go first; splits and transfer links cascade
DELETE FROM books.general_ledger gl WHERE gl.bank_transaction_id = ANY( a_transaction_ids );
DELETE FROM bank.transaction t WHERE t.transaction_id = ANY( a_transaction_ids );

UPDATE bank.import_file f
	SET voided_at = now(), void_reason = btrim( s_reason )
	WHERE f.import_file_id = n_import_file_id;

PERFORM fact_tbl.populate_account_summary_by_month();

RETURN NEXT;
END;

$$ LANGUAGE plpgsql;
