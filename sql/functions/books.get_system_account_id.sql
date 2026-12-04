DROP FUNCTION IF EXISTS books.get_system_account_id;

-- ============================================================
-- Function : books.get_system_account_id(varchar)
-- ============================================================
-- Purpose  : Returns the ledger account chosen for a system role (see books.system_account), for
--            stored functions that must not depend on an account's description.
--
-- Parameters
--   s_role  (varchar) : The role, currently 'cash_in_transit'.
--
-- Returns  : int4 — the account id.
--
-- Raises   : object_not_in_prerequisite_state (55000) when no account is chosen for the role; the HINT says
--            where to choose one.
--
-- Usage
--   SELECT books.get_system_account_id('cash_in_transit');
--
-- Dependencies
--   Tables    : books.system_account
-- ============================================================
CREATE OR REPLACE FUNCTION books.get_system_account_id ( s_role varchar )
RETURNS int4 AS $$
DECLARE
    v_account_id int4;
BEGIN
    IF s_role IS NULL THEN
        RAISE EXCEPTION 's_role must not be NULL'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    SELECT sa.account_id INTO v_account_id
    FROM books.system_account AS sa
    WHERE sa.system_account_role = s_role;

    IF v_account_id IS NULL THEN
        RAISE EXCEPTION 'No account is chosen for the system role %', s_role
            USING ERRCODE = 'object_not_in_prerequisite_state',
                  HINT = 'Choose it in Setup > System accounts';
    END IF;

    RETURN v_account_id;
END;
$$ LANGUAGE plpgsql;
