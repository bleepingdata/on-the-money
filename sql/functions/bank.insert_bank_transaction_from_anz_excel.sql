DROP FUNCTION IF EXISTS bank.insert_bank_transaction_from_anz_excel;

-- ============================================================
-- Function : bank.insert_bank_transaction_from_anz_excel(varchar, varchar)
-- ============================================================
-- Purpose  : Loads bank transactions from the load.anz_excel staging table
--            into bank.transaction, first removing any existing transactions
--            (and their general ledger rows) whose transaction and processed
--            dates overlap with the loaded data,
--            then returning the new import identifier.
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
--
-- Returns  : int8 — the import identifier assigned to this batch of transactions.
--
-- Usage
--   SELECT bank.insert_bank_transaction_from_anz_excel(
--       s_bank_account_description := 'Tractor Bank Current Account'
--   );
--
-- Dependencies
--   Tables    : bank.account, bank.transaction, books.general_ledger, load.anz_excel
--   Sequences : bank.import_identifier
-- ============================================================
CREATE OR REPLACE FUNCTION bank.insert_bank_transaction_from_anz_excel ( s_bank_account_number varchar(56) = NULL,
s_bank_account_description varchar(256) = NULL ) 
RETURNS int8 AS $$ 
DECLARE n_bank_account_id int;
n_import_identifier int8;
v_is_newest_first boolean;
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

-- remove any existing bank transactions, based on transaction and processed_dates matching in the imported data
-- general ledger rows reference the transactions being replaced, so remove them first; the import regenerates them
DELETE FROM
	books.general_ledger gl
		USING bank.transaction t, load.anz_excel a
		WHERE
			gl.bank_transaction_id = t.transaction_id
			AND t.bank_account_id = n_bank_account_id
			AND CAST( a."Transaction Date" AS date ) = t.transaction_date
			AND CAST( a."Processed Date" AS date ) = t.processed_date;

WITH distinct_loaded_dates AS (
SELECT
	CAST( a."Transaction Date" AS date ) AS transaction_date,
	CAST( a."Processed Date" AS date ) AS processed_date
FROM
	load.anz_excel a ) DELETE FROM
	bank.transaction t
		USING distinct_loaded_dates
		WHERE
			distinct_loaded_dates.transaction_date = t.transaction_date
			AND distinct_loaded_dates.processed_date = t.processed_date
			AND t.bank_account_id = n_bank_account_id;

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
			"To/FROM Account Number",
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