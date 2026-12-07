DROP FUNCTION IF EXISTS bank.insert_bank_transaction_from_ofx;

-- ============================================================
-- Function : bank.insert_bank_transaction_from_ofx(int4, boolean)
-- ============================================================
-- Purpose  : Loads bank transactions from the load.ofx staging table
--            into bank.transaction for a specific bank account, then
--            returning the new import identifier.
--            A file transaction already imported (same FITID) makes the import
--            fail, so nothing is deleted by accident. With
--            b_overwrite those transactions and their general ledger rows
--            are replaced instead. Other transactions on the same dates are
--            kept, so statements that share a date do not clash. Rows
--            imported before FITID was stored have none and never match.
--            Rows are inserted oldest first, in the order the bank listed them
--            (the real order within a date), so transaction_id follows it and
--            file_sequence records each row's place in the file (1 = oldest).
--            A file listed newest first (first row dated after the last, as ANZ
--            does) is inserted in reverse staging order. OFX has no balances to
--            check this against, so a file whose rows all share one date is taken as
--            listed oldest first.
--
-- Parameters
--   n_bank_account_id  (int4) : The internal bank account ID to import
--                               transactions for.
--   b_overwrite        (boolean): TRUE to replace transactions already imported; FALSE (default)
--                               to raise an error naming them.
--
-- Returns  : int8 — the import identifier assigned to this batch of transactions.
--
-- Usage
--   SELECT bank.insert_bank_transaction_from_ofx(n_bank_account_id := 3);
--   SELECT bank.insert_bank_transaction_from_ofx(n_bank_account_id := 3, b_overwrite := TRUE);
--
-- Dependencies
--   Functions : bank.remove_duplicate_bank_transactions
--   Tables    : bank.account, bank.transaction, load.ofx
--   Sequences : bank.import_identifier
-- ============================================================
CREATE OR REPLACE FUNCTION bank.insert_bank_transaction_from_ofx ( n_bank_account_id int4 = NULL,
b_overwrite boolean = FALSE ) 
RETURNS int8 AS $$ 
DECLARE n_import_identifier int8;
v_is_newest_first boolean;
a_duplicate_ids int8[];
BEGIN

-- A file is newest first when its first dated row is later than its last; a single-date file counts as oldest first
SELECT COALESCE(
	( SELECT o.dtposted FROM load.ofx o
		WHERE o.bank_account_id = n_bank_account_id AND o.dtposted IS NOT NULL
		ORDER BY o.line_id ASC LIMIT 1 )
	> ( SELECT o.dtposted FROM load.ofx o
		WHERE o.bank_account_id = n_bank_account_id AND o.dtposted IS NOT NULL
		ORDER BY o.line_id DESC LIMIT 1 ),
	FALSE ) INTO
		v_is_newest_first;

SELECT
	nextval('bank.import_identifier') INTO
		n_import_identifier;

-- A transaction already imported is one with the same FITID. Other transactions on the same date are left alone.
SELECT
	array_agg( t.transaction_id ) INTO
		a_duplicate_ids
	FROM
		bank.transaction t
		INNER JOIN load.ofx o ON o.bank_account_id = t.bank_account_id AND o.fitid = t.fitid
	WHERE
		t.bank_account_id = n_bank_account_id;

PERFORM bank.remove_duplicate_bank_transactions( n_bank_account_id, a_duplicate_ids, b_overwrite );

-- add to staging tables
 INSERT INTO
		bank.transaction ( bank_account_friendly_name,
		bank_account_number,
		bank_account_id,
		import_identifier,
		import_datetime,
		transaction_date,
		processed_date,
		amount,
		type,
		ofx_name,
		ofx_memo,
		fitid,
		file_sequence) SELECT
			a.external_friendly_name,
			a.external_unique_identifier,
			a.bank_account_id,
			n_import_identifier,
			now(),
			CAST( o.dtposted AS date ),
			CAST ( o.dtposted AS date ),
			CAST( o.trnamt AS money ),
			o.trntype,
			o.name,
			o.memo,
			o.fitid,
			-- 1 = the oldest row of the file, whichever way the bank listed it
			CAST( ROW_NUMBER() OVER ( ORDER BY CASE WHEN v_is_newest_first THEN -o.line_id ELSE o.line_id END ) AS int )
		FROM
			load.ofx o
			INNER JOIN bank.account a ON o.bank_account_id = a.bank_account_id
		WHERE o.bank_account_id=n_bank_account_id
		-- identity values are assigned in this order, so same-day rows keep their real sequence
		ORDER BY CASE WHEN v_is_newest_first THEN -o.line_id ELSE o.line_id END;

RETURN n_import_identifier;
END;

$$ LANGUAGE plpgsql;