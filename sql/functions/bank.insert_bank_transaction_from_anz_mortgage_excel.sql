DROP FUNCTION IF EXISTS bank.insert_bank_transaction_from_anz_mortgage_excel;

-- ============================================================
-- Function : bank.insert_bank_transaction_from_anz_mortgage_excel(varchar, varchar, boolean)
-- ============================================================
-- Purpose  : Loads mortgage transactions from the load.anz_mortgage_excel staging
--            table into bank.transaction, then returning the new import identifier.
--            Existing transactions on a loaded date make the import fail, so nothing
--            is deleted by accident. With b_overwrite they and their general
--            ledger rows are replaced instead.
--            Rows are inserted oldest first, in the order the bank listed them
--            (the real order, whatever the dates say), so transaction_id follows
--            it and file_sequence records each row's place in the file (1 = oldest).
--            A file listed newest first is inserted in reverse staging order. Which
--            way a file is listed is read from its balances (bank.is_file_newest_first),
--            else from its first and last dates.
--            ANZ lists a mortgage's balance as the amount owed (positive), while the
--            debt account's balance is negative (a drawdown is a negative amount), so
--            the file's balance is stored with its sign reversed.
--
-- Parameters
--   s_bank_account_number      (varchar) : ANZ mortgage account number (external_unique_identifier); optional
--                                          if s_bank_account_description is provided.
--   s_bank_account_description (varchar) : Description of the bank account to match (bank.account.description);
--                                          optional if s_bank_account_number is provided.
--   b_overwrite                (boolean) : TRUE to replace transactions already imported; FALSE (default)
--                                          to raise an error naming them.
--
-- Returns  : int8 — the import identifier assigned to this batch of transactions.
--
-- Usage
--   SELECT bank.insert_bank_transaction_from_anz_mortgage_excel(
--       s_bank_account_description := 'Tractor Bank Mortgage'
--   );
--
-- Dependencies
--   Functions : bank.is_file_newest_first, bank.remove_duplicate_bank_transactions
--   Tables    : bank.account, bank.transaction, load.anz_mortgage_excel
--   Sequences : bank.import_identifier
-- ============================================================
CREATE OR REPLACE FUNCTION bank.insert_bank_transaction_from_anz_mortgage_excel ( s_bank_account_number varchar(56) = NULL,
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
		a.external_unique_identifier = COALESCE( rtrim(s_bank_account_number),
		a.external_unique_identifier )
		AND a.description = COALESCE( rtrim(s_bank_account_description),
		a.description )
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

-- The direction of the file: first from its running balances, which chain whichever way the lines are listed;
-- else a file is newest first when its first dated row is later than its last; a single-date file counts as oldest first
SELECT COALESCE(
	bank.is_file_newest_first(
		array_agg( CAST( CAST( a."Amount" AS money ) AS numeric ) ORDER BY a.line_id ),
		array_agg( - CAST( CAST( NULLIF( a."Balance", '' ) AS money ) AS numeric ) ORDER BY a.line_id ) ),
	( SELECT CAST( a2."Date" AS date ) FROM load.anz_mortgage_excel a2
	WHERE a2."Date" IS NOT NULL ORDER BY a2.line_id ASC LIMIT 1 )
	> ( SELECT CAST( a2."Date" AS date ) FROM load.anz_mortgage_excel a2
	WHERE a2."Date" IS NOT NULL ORDER BY a2.line_id DESC LIMIT 1 ),
	FALSE ) INTO
	v_is_newest_first
	FROM load.anz_mortgage_excel a;

-- transactions already imported are those on a loaded date (a file has no id to match on)
SELECT
	array_agg( t.transaction_id ) INTO
		a_duplicate_ids
	FROM
		bank.transaction t
	WHERE
		t.bank_account_id = n_bank_account_id
		AND EXISTS (
			SELECT 1 FROM load.anz_mortgage_excel a
			WHERE CAST( a."Date" AS date ) = t.transaction_date );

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
		reference,
		file_sequence ) SELECT
			a.bank_account_friendly_name,
			a.bank_account_number,
			n_bank_account_id,
			n_import_identifier,
			now(),
			CAST( a."Date" AS date ),
			CAST ( a."Date" AS date ),
			CAST( a."Amount" AS money ),
			CAST( NULLIF( a."Balance", '' ) AS money ) * -1,
			NULL,
			NULL,
			a."Details",
			NULL,
			NULL,
			NULL,
			-- 1 = the oldest row of the file, whichever way the bank listed it
			CAST( ROW_NUMBER() OVER ( ORDER BY CASE WHEN v_is_newest_first THEN -a.line_id ELSE a.line_id END ) AS int )
		FROM
			load.anz_mortgage_excel a
		-- identity values are assigned in this order, so same-day rows keep their real sequence
		ORDER BY CASE WHEN v_is_newest_first THEN -a.line_id ELSE a.line_id END;

RETURN n_import_identifier;
END;

$$ LANGUAGE plpgsql;