DROP FUNCTION IF EXISTS bank.insert_bank_transaction_from_anz_excel;

-- ============================================================
-- Function : bank.insert_bank_transaction_from_anz_excel(varchar, varchar, boolean)
-- ============================================================
-- Purpose  : Loads bank transactions from the load.anz_excel staging table
--            into bank.transaction, then returning the new import identifier.
--            Existing transactions on a loaded transaction and processed date
--            make the import fail, so nothing is deleted by accident. With
--            b_overwrite they and their general ledger rows are replaced instead.
--            Rows are inserted in the order the bank listed them within
--            each day (oldest first), so transaction_id reflects the real
--            order. A file listed newest first (first row dated after the
--            last) is inserted in reverse staging order.
--
-- Parameters
--   s_bank_account_number      (varchar) : ANZ account number to match (external_unique_identifier); optional
--                                          if s_bank_account_description is provided.
--   s_bank_account_description (varchar) : Description of the bank account to match (bank.account.description);
--                                          optional if s_bank_account_number is provided.
--   b_overwrite                (boolean) : TRUE to replace transactions already imported; FALSE (default)
--                                          to raise an error naming them.
--
-- Returns  : int8 — the import identifier assigned to this batch of transactions.
--
-- Usage
--   SELECT bank.insert_bank_transaction_from_anz_excel(
--       s_bank_account_description := 'Tractor Bank Current Account'
--   );
--
-- Dependencies
--   Functions : bank.remove_duplicate_bank_transactions
--   Tables    : bank.account, bank.transaction, load.anz_excel
--   Sequences : bank.import_identifier
-- ============================================================
CREATE OR REPLACE FUNCTION bank.insert_bank_transaction_from_anz_excel ( s_bank_account_number varchar(56) = NULL,
s_bank_account_description varchar(256) = NULL,
b_overwrite boolean = FALSE ) 
RETURNS int8 AS $$ 
DECLARE n_bank_account_id int;
n_import_identifier int8;
v_is_newest_first boolean;
a_duplicate_ids int8[];
BEGIN

 SELECT
	a.bank_account_id INTO
		n_bank_account_id
	FROM
		bank.account a
	WHERE
		-- Match on account number if provided
		a.external_unique_identifier = COALESCE( rtrim(s_bank_account_number),
		a.external_unique_identifier )
		-- Match on description if provided
		AND a.description = COALESCE( rtrim(s_bank_account_description),
		a.description )
		-- Ensure at least one search parameter was passed
		AND ( s_bank_account_number IS NOT NULL
		OR s_bank_account_description IS NOT NULL );

IF n_bank_account_id IS NULL THEN RAISE EXCEPTION 'Nonexistent s_bank_account_number or s_bank_account_description --> %, %',
s_bank_account_number,
s_bank_account_description
	USING HINT = 'Please check incoming parameters for s_bank_account_number and s_bank_account_description';
END IF;

SELECT
	nextval('bank.import_identifier') INTO
		n_import_identifier;

-- A file is newest first when its first dated row is later than its last; a single-date file counts as oldest first
SELECT COALESCE(
	( SELECT CAST( a."Transaction Date" AS date ) FROM load.anz_excel a
	WHERE a."Transaction Date" IS NOT NULL ORDER BY a.line_id ASC LIMIT 1 )
	> ( SELECT CAST( a."Transaction Date" AS date ) FROM load.anz_excel a
	WHERE a."Transaction Date" IS NOT NULL ORDER BY a.line_id DESC LIMIT 1 ),
	FALSE ) INTO
	v_is_newest_first;

-- transactions already imported are those on a loaded transaction and processed date (a file has no id to match on)
SELECT
	array_agg( t.transaction_id ) INTO
		a_duplicate_ids
	FROM
		bank.transaction t
	WHERE
		t.bank_account_id = n_bank_account_id
		AND EXISTS (
			SELECT 1 FROM load.anz_excel a
			WHERE CAST( a."Transaction Date" AS date ) = t.transaction_date
			AND CAST( a."Processed Date" AS date ) = t.processed_date );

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
		balance,
		other_party_bank_account_number,
		type,
		details,
		particulars,
		code,
		reference ) SELECT
			a.bank_account_friendly_name,
			a.bank_account_number,
			n_bank_account_id,
			n_import_identifier,
			now(),
			CAST( a."Transaction Date" AS date ),
			CAST ( a."Processed Date" AS date ),
			CAST( a."Amount" AS money ),
			CAST( a."Balance" AS money ),
			"To/From Account Number",
			a."Type",
			a."Details",
			a."Particulars",
			a."Code",
			a."Reference"
		FROM
			load.anz_excel a
		-- identity values are assigned in this order, so same-day rows keep their real sequence
		ORDER BY CASE WHEN v_is_newest_first THEN -a.line_id ELSE a.line_id END;

RETURN n_import_identifier;
END;

$$ LANGUAGE plpgsql;