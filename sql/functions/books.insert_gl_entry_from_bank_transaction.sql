DROP FUNCTION IF EXISTS books.insert_gl_entry_from_bank_transaction;

-- ============================================================
-- Function : books.insert_gl_entry_from_bank_transaction(int8)
-- ============================================================
-- Purpose  : Resolves GL debit/credit accounts for a bank transaction using
--            its matched import rule, deletes any existing GL entries for that
--            transaction, and posts a new double-entry GL record via
--            books.insert_gl_entry_basic. When no import rule gives the accounts, the
--            bank side is the bank account's own ledger account (so that account's
--            balance matches the bank balance) and the other side is the uncategorised
--            debit or credit account.
--            A transaction the user linked to an account by hand
--            (bank.transaction.manual_account_id) keeps that account on the
--            non-bank side instead of the rule's. A transaction the user split between
--            two accounts (bank.transaction_split) posts each part, with its own amount,
--            to the non-bank side instead.
--            The shipped default rules use the built-in Cash account as a placeholder for the
--            bank side; that side posts to the bank account's own ledger account instead. A
--            default income rule on a liability account (a credit card payment or refund, a loan
--            advance) is not income, so such a deposit stays on uncategorised credit. A default rule
--            is one that matches only on the bank account, type and direction; a rule the user made
--            with a wildcard or text fields is specific, so it is honoured on a liability account too.
--            A transaction with a zero amount (such as a mortgage interest rate change line) is
--            not posted: any existing entry is deleted and no new one is made.
--
-- Parameters
--   n_transaction_id  (int8) : The bank transaction ID to post to the GL.
--
-- Returns  : int — always returns 1 on success.
--
-- Usage
--   PERFORM books.insert_gl_entry_from_bank_transaction(12345);
--
-- Dependencies
--   Tables    : bank.transaction, bank.import_rule, bank.import_rule_gl_matrix,
--               bank.bank_account_gl_account_link, bank.transaction_split, books.general_ledger,
--               books.account
--   Functions : books.insert_gl_entry_basic
-- ============================================================
CREATE OR REPLACE FUNCTION books.insert_gl_entry_from_bank_transaction (
n_transaction_id int8
)
RETURNS int AS $$
DECLARE n_import_rule_type_id int2;
n_amount numeric(16,2);
n_debit_account_id int;
n_debit_account_balance numeric(16,2);
n_debit_amount numeric(16,2);
n_credit_account_id int;
n_credit_amount numeric(16,2);
n_debit_account_id_2 int;
n_debit_amount_2 numeric(16,2);
n_credit_account_id_2 int;
n_credit_amount_2 numeric(16,2);
d_gl_date date;
s_memo varchar(256);
n_bank_account_id int4;
b_bank_account_is_debit boolean;
n_matched_import_rule_id int4;
n_manual_account_id int4;
n_link_account_id int4;
n_split_account_id_1 int4;
n_split_amount_1 numeric(16,2);
n_split_account_id_2 int4;
n_split_amount_2 numeric(16,2);
b_has_gl_matrix boolean;
n_cash_placeholder_id int4;
s_other_side_type varchar(50);
b_generic_rule boolean := FALSE;
BEGIN

	SELECT t.manual_account_id INTO n_manual_account_id
		FROM bank.transaction t WHERE t.transaction_id = n_transaction_id;

	SELECT INTO n_import_rule_type_id
		ir.import_rule_type_id
		FROM bank.transaction t
			LEFT JOIN bank.import_rule ir ON t.matched_import_rule_id = ir.import_rule_id
		WHERE t.transaction_id=n_transaction_id;
	
	DELETE FROM books.general_ledger WHERE bank_transaction_id = n_transaction_id;

	-- A zero amount (e.g. a mortgage interest rate change line) moves no money, so it has no ledger entry
	IF EXISTS (SELECT 1 FROM bank.transaction AS t WHERE t.transaction_id = n_transaction_id AND t.amount = 0)
	THEN
		RETURN 1;
	END IF;

	IF (n_import_rule_type_id IS NULL)
	THEN
		n_import_rule_type_id = 1; /* Standard */
	END IF;

	SELECT 
		INTO n_debit_account_id, n_debit_amount, n_credit_account_id, n_credit_amount, d_gl_date, 
		n_bank_account_id, b_bank_account_is_debit, n_matched_import_rule_id, s_memo,
		n_link_account_id, b_has_gl_matrix
		COALESCE(irg.debit_account_id_1,(SELECT account_id FROM books.account WHERE description='uncategorised debit')),
		ABS(t.amount),
		COALESCE(irg.credit_account_id_1,(SELECT account_id FROM books.account WHERE description='uncategorised credit')),
		ABS(t.amount),
		t.processed_date,
		t.bank_account_id,
		CASE WHEN t.amount > 0 
		    THEN TRUE
		    ELSE FALSE END, -- b_bank_account_is_debit
		t.matched_import_rule_id,
		'imported',
		b_g.account_id,
		irg.import_rule_id IS NOT NULL
	FROM bank.transaction t
		LEFT JOIN bank.import_rule ir ON t.matched_import_rule_id = ir.import_rule_id
		LEFT JOIN bank.import_rule_gl_matrix irg ON ir.import_rule_id = irg.import_rule_id
	    LEFT JOIN bank.bank_account_gl_account_link b_g ON t.bank_account_id = b_g.bank_account_id AND b_g.is_default=TRUE
	WHERE t.transaction_id = n_transaction_id;

	-- The shipped default rules name the built-in Cash account as a placeholder for the bank side. Post that side to the
	-- bank account's own ledger account instead, so a credit card or mortgage is moved by its own transactions
	SELECT a.account_id INTO n_cash_placeholder_id FROM books.account AS a WHERE a.description = 'Cash';

	-- A rule with no wildcard and no text field matches on the type alone: a default rule, not a decision about this text
	SELECT COALESCE(irf.wildcard_field IS NULL AND irf.details IS NULL AND irf.particulars IS NULL AND irf.code IS NULL
			AND irf.reference IS NULL AND irf.ofx_name IS NULL AND irf.ofx_memo IS NULL, FALSE)
		INTO b_generic_rule
		FROM bank.import_rule_fields_to_match AS irf WHERE irf.import_rule_id = n_matched_import_rule_id;

	IF b_has_gl_matrix AND n_link_account_id IS NOT NULL AND n_link_account_id <> n_cash_placeholder_id
		AND ((b_bank_account_is_debit AND n_debit_account_id = n_cash_placeholder_id)
			OR (NOT b_bank_account_is_debit AND n_credit_account_id = n_cash_placeholder_id))
	THEN
		IF b_bank_account_is_debit
		THEN
			n_debit_account_id := n_link_account_id;
			SELECT t.account_type INTO s_other_side_type
				FROM books.account AS a INNER JOIN books.account_type AS t ON a.account_type_id = t.account_type_id
				WHERE a.account_id = n_credit_account_id;
		ELSE
			n_credit_account_id := n_link_account_id;
		END IF;

		-- A deposit on a liability account (a card payment or refund, a loan advance) is not income. The default income
		-- rule would say it is, so leave it uncategorised until the user links or makes a rule for it. A rule the user
		-- made for this text (a wildcard or text fields) is their decision, so it stands
		IF b_bank_account_is_debit AND s_other_side_type = 'revenue' AND b_generic_rule
			AND EXISTS (SELECT 1 FROM books.account AS a INNER JOIN books.account_type AS t ON a.account_type_id = t.account_type_id
						WHERE a.account_id = n_link_account_id AND t.account_type = 'liability')
		THEN
			n_credit_account_id := (SELECT account_id FROM books.account WHERE description = 'uncategorised credit');
			n_matched_import_rule_id := NULL;
		END IF;
	END IF;

	-- Without a rule's accounts the bank side is the bank account's own ledger account, so the entry moves
	-- that account; only the non-bank side stays uncategorised
	IF NOT b_has_gl_matrix AND n_link_account_id IS NOT NULL
	THEN
		IF b_bank_account_is_debit
		THEN
			n_debit_account_id := n_link_account_id;
		ELSE
			n_credit_account_id := n_link_account_id;
		END IF;
	END IF;

	-- A manual link replaces only the non-bank side
	IF n_manual_account_id IS NOT NULL
	THEN
		IF b_bank_account_is_debit
		THEN
			n_credit_account_id := n_manual_account_id;
		ELSE
			n_debit_account_id := n_manual_account_id;
		END IF;
		-- The rule no longer decided this entry
		n_matched_import_rule_id := NULL;
		s_memo := 'imported (linked manually)';
	END IF;

	-- A split replaces the whole non-bank side with its two parts, each with its own amount
	SELECT s1.account_id, s1.amount, s2.account_id, s2.amount
	INTO n_split_account_id_1, n_split_amount_1, n_split_account_id_2, n_split_amount_2
	FROM bank.transaction_split AS s1
		INNER JOIN bank.transaction_split AS s2
			ON s2.transaction_id = s1.transaction_id
			AND s2.transaction_split_id > s1.transaction_split_id
	WHERE s1.transaction_id = n_transaction_id;

	IF n_split_account_id_1 IS NOT NULL
	THEN
		IF b_bank_account_is_debit
		THEN
			n_credit_account_id := n_split_account_id_1;
			n_credit_amount := n_split_amount_1;
			n_credit_account_id_2 := n_split_account_id_2;
			n_credit_amount_2 := n_split_amount_2;
		ELSE
			n_debit_account_id := n_split_account_id_1;
			n_debit_amount := n_split_amount_1;
			n_debit_account_id_2 := n_split_account_id_2;
			n_debit_amount_2 := n_split_amount_2;
		END IF;
		-- The rule no longer decided this entry
		n_matched_import_rule_id := NULL;
		s_memo := 'imported (split manually)';
	END IF;


	PERFORM books.insert_gl_entry_basic(n_gl_type_id:=2::int2, -- bank transaction 
		n_debit_account_id:=n_debit_account_id::int4, 
		n_debit_amount:=n_debit_amount::numeric(16,2), 
		n_credit_account_id:=n_credit_account_id::int4, 
		n_credit_amount:=n_credit_amount::numeric(16,2), 
		n_debit_account_id_2:=n_debit_account_id_2::int4, 
		n_debit_amount_2:=n_debit_amount_2::numeric(16,2), 
		n_credit_account_id_2:=n_credit_account_id_2::int4, 
		n_credit_amount_2:=n_credit_amount_2::numeric(16,2), 
		d_gl_date:=d_gl_date::date, 
		s_memo:=s_memo::varchar,
		n_bank_account_id:=n_bank_account_id::int4,
		b_bank_account_is_debit:=b_bank_account_is_debit::boolean,
		n_bank_transaction_id:=n_transaction_id::int8,
	    n_matched_import_rule_id:=n_matched_import_rule_id::int4);
	
	RETURN 1;
END;

$$ LANGUAGE plpgsql;