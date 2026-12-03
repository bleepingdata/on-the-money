DROP FUNCTION IF EXISTS bank.insert_bank_transaction_from_ofx;

-- ============================================================
-- Function : bank.insert_bank_transaction_from_ofx(int4)
-- ============================================================
-- Purpose  : Loads bank transactions from the load.ofx staging table
--            into bank.transaction for a specific bank account, first
--            removing any existing transactions (and their general ledger
--            rows) whose date matches the loaded data, then returning the
--            new import identifier.
--            Rows are inserted in the order the bank listed them within
--            each day (oldest first), so transaction_id reflects the real
--            order. A file listed newest first (first row dated after the
--            last) is inserted in reverse staging order.
--
-- Parameters
--   n_bank_account_id  (int4) : The internal bank account ID to import
--                               transactions for.
--
-- Returns  : int8 — the import identifier assigned to this batch of transactions.
--
-- Usage
--   SELECT bank.insert_bank_transaction_from_ofx(n_bank_account_id := 3);
--
-- Dependencies
--   Tables    : bank.account, bank.transaction, books.general_ledger, load.ofx
--   Sequences : bank.import_identifier
-- ============================================================
CREATE OR REPLACE FUNCTION bank.insert_bank_transaction_from_ofx ( n_bank_account_id int4 = NULL ) 
RETURNS int8 AS $$ 
DECLARE n_import_identifier int8;
v_is_newest_first boolean;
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

-- general ledger rows reference the transactions being replaced, so remove them first; the import regenerates them
DELETE FROM
	books.general_ledger gl
		USING bank.transaction t
		WHERE
			gl.bank_transaction_id = t.transaction_id
			AND t.bank_account_id = n_bank_account_id
			AND t.transaction_date IN (
				SELECT CAST( a.dtposted AS date ) FROM load.ofx a WHERE a.bank_account_id = n_bank_account_id );

WITH distinct_loaded_dates AS (
SELECT
	CAST( a.dtposted AS date ) AS transaction_date
FROM
	load.ofx a
WHERE a.bank_account_id = n_bank_account_id) DELETE FROM
	bank.transaction t
		USING distinct_loaded_dates
		WHERE
			distinct_loaded_dates.transaction_date = t.transaction_date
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
		type,
		ofx_name,
		ofx_memo) SELECT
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
			o.memo
		FROM
			load.ofx o
			INNER JOIN bank.account a ON o.bank_account_id = a.bank_account_id
		WHERE o.bank_account_id=n_bank_account_id
		-- identity values are assigned in this order, so same-day rows keep their real sequence
		ORDER BY CASE WHEN v_is_newest_first THEN -o.line_id ELSE o.line_id END;

RETURN n_import_identifier;
END;

$$ LANGUAGE plpgsql;