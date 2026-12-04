DROP FUNCTION IF EXISTS books.set_system_account;

-- ============================================================
-- Function : books.set_system_account(varchar, int4)
-- ============================================================
-- Purpose  : Chooses the ledger account for a system role (see books.system_account), replacing any earlier
--            choice. Existing import rules and ledger entries keep the account ids they already have;
--            only what is done from now on uses the new account.
--            cash_in_transit must be an asset account that is not a bank account's own ledger account.
--
-- Parameters
--   s_role        (varchar) : The role, currently 'cash_in_transit'.
--   n_account_id  (int4)    : The ledger account to use.
--
-- Returns  : void
--
-- Raises   : no_data_found (P0002) when the account does not exist; invalid_parameter_value (22023) when the
--            role is unknown or the account is the wrong kind for it.
--
-- Usage
--   PERFORM books.set_system_account('cash_in_transit', 42);
--
-- Dependencies
--   Tables    : books.account, books.account_type, books.system_account, bank.bank_account_gl_account_link
-- ============================================================
CREATE OR REPLACE FUNCTION books.set_system_account ( s_role varchar, n_account_id int4 )
RETURNS void AS $$
DECLARE
    v_account_type varchar;
BEGIN
    IF s_role IS NULL OR n_account_id IS NULL THEN
        RAISE EXCEPTION 'Both the role and the account are required, received: % and %', s_role, n_account_id
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    IF s_role NOT IN ('cash_in_transit') THEN
        RAISE EXCEPTION 'Unknown system role: %', s_role
            USING ERRCODE = 'invalid_parameter_value',
                  HINT = 'The roles are listed by books.get_system_accounts';
    END IF;

    SELECT t.account_type INTO v_account_type
    FROM books.account AS a
        INNER JOIN books.account_type AS t ON t.account_type_id = a.account_type_id
    WHERE a.account_id = n_account_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Account not found: %', n_account_id
            USING ERRCODE = 'P0002', HINT = 'Check that the account exists in books.account';
    END IF;

    IF v_account_type <> 'asset' THEN
        RAISE EXCEPTION 'Account % is a % account; the Cash in Transit account must be an asset', n_account_id, v_account_type
            USING ERRCODE = 'invalid_parameter_value',
                  HINT = 'Choose an asset account, or add one in Setup > Chart of accounts';
    END IF;

    -- A bank account's own ledger account holds its balance, so it cannot also hold money in transit
    IF EXISTS (SELECT 1 FROM bank.bank_account_gl_account_link AS l WHERE l.account_id = n_account_id)
        OR EXISTS (SELECT 1 FROM books.account AS a WHERE a.account_id = n_account_id AND a.bank_account_id IS NOT NULL) THEN
        RAISE EXCEPTION 'Account % is the ledger account of a bank account and cannot be the Cash in Transit account', n_account_id
            USING ERRCODE = 'invalid_parameter_value',
                  HINT = 'Choose an asset account that no bank account uses';
    END IF;

    INSERT INTO books.system_account (system_account_role, account_id)
    VALUES (s_role, n_account_id)
    ON CONFLICT (system_account_role)
    DO UPDATE SET account_id = EXCLUDED.account_id, row_modification_date = current_timestamp;
END;
$$ LANGUAGE plpgsql;
