"""
Module: otm.web.accounts
Purpose: Views and administers chart-of-accounts (ledger) accounts and bank accounts for the web app.

Ledger accounts can be added, edited and, when nothing uses them, deleted. Bank accounts can be added
(with their ledger account, link and optional opening balance, exactly as default data creates them)
and edited; they are closed by setting a close date rather than deleted, because their history stays
in the ledger. Accounts that stored functions and import rules refer to by name are protected: they
cannot be deleted, renamed, re-coded or re-typed. So is any account chosen in Setup > System accounts
(for example Cash in Transit), whatever its name.
"""
import logging
import re
from typing import Any

import psycopg2
import psycopg2.errors

from otm.config import bank_config
from otm.config.fields import date_field, text_field
from otm.web.lookups import LookupConflictError, LookupNotFoundError

logger = logging.getLogger(__name__)

DEFAULT_CLOSE_DATE = "2099-12-31"
_CODE_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,10}$")
_MAX_DESCRIPTION_LENGTH = 50

# Accounts that stored functions, views or default import rules look up by description (account 0 by id)
PROTECTED_LEDGER_DESCRIPTIONS = (
    "unknown account", "uncategorised debit", "uncategorised credit", "Cash",
    "Opening Balance Equity", "Other Income", "Other Expense", "Bank Charges",
)


class AccountNotFoundError(LookupNotFoundError):
    """The requested account does not exist."""


class AccountConflictError(LookupConflictError):
    """The change is refused: a duplicate, a protected account, or an account that is in use."""


def _clean(data: Any) -> dict:
    """
    Checks the request body is an object and drops blank values, so optional fields can be sent as ''.

    Args:
        data: The decoded request body.

    Returns:
        The body without None or blank-string values.

    Raises:
        ValueError: If the body is not a JSON object.

    Example:
        >>> _clean({"description": "Cash", "close_date": ""})
        {'description': 'Cash'}
    """
    if not isinstance(data, dict):
        raise ValueError("Request body must be a JSON object")
    return {key: value for key, value in data.items()
            if value is not None and not (isinstance(value, str) and not value.strip())}


def _ledger_fields(data: Any) -> dict:
    """
    Validates the body of a ledger account add or update request.

    Args:
        data: The decoded request body: account_code, description, account_type, open_date, optional close_date.

    Returns:
        The validated values with date objects.

    Raises:
        ValueError: If a field is missing or invalid, or the close date is before the open date.

    Example:
        >>> _ledger_fields({"account_code": "10201", "description": "Savings", "account_type": "asset",
        ...                 "open_date": "2024-01-01"})["account_code"]
        '10201'
    """
    entry = _clean(data)
    context = "account"
    code = text_field(entry, "account_code", context, 10)
    if not _CODE_PATTERN.match(code):
        raise ValueError("account_code must be 1-10 letters, digits, '.', '_' or '-'.")
    description = text_field(entry, "description", context, _MAX_DESCRIPTION_LENGTH)
    account_type = text_field(entry, "account_type", context, 50)
    open_date = date_field(entry, "open_date", context)
    close_date = date_field(entry, "close_date", context, DEFAULT_CLOSE_DATE)
    if close_date < open_date:
        raise ValueError("close_date is before open_date.")
    return {"account_code": code, "description": description, "account_type": account_type,
            "open_date": open_date, "close_date": close_date}


def get_ledger_account(conn: "psycopg2.extensions.connection", account_id: int) -> dict:
    """
    Reads one ledger account with its usage.

    Args:
        conn: Open psycopg2 connection.
        account_id: Primary key of the account.

    Returns:
        Dict of account_id, account_code, description, account_type, open_date, close_date,
        transaction_count, is_linked_to_bank_account and is_protected.

    Raises:
        AccountNotFoundError: If the account does not exist.
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> get_ledger_account(conn, 1)["description"]
        'unknown account'
    """
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT a.account_id, a.account_code, a.description, t.account_type, a.open_date, a.close_date, "
            "(SELECT COUNT(*) FROM books.general_ledger AS gl WHERE gl.account_id = a.account_id), "
            "EXISTS (SELECT 1 FROM bank.bank_account_gl_account_link AS l WHERE l.account_id = a.account_id), "
            "EXISTS (SELECT 1 FROM books.system_account AS sa WHERE sa.account_id = a.account_id) "
            "FROM books.account AS a "
            "INNER JOIN books.account_type AS t ON t.account_type_id = a.account_type_id "
            "WHERE a.account_id = %s::int",
            (account_id,)
        )
        row = cur.fetchone()
        if row is None:
            raise AccountNotFoundError(f"Account {account_id} not found")
        return {"account_id": row[0], "account_code": row[1].strip(), "description": row[2], "account_type": row[3],
                "open_date": row[4].isoformat(), "close_date": row[5].isoformat(), "transaction_count": row[6],
                "is_linked_to_bank_account": row[7],
                # An account chosen in Setup > System accounts (for example Cash in Transit) is built in too
                "is_protected": row[0] == 0 or row[2] in PROTECTED_LEDGER_DESCRIPTIONS or row[8]}
    except psycopg2.DatabaseError:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def add_ledger_account(conn: "psycopg2.extensions.connection", data: Any) -> int:
    """
    Adds a ledger account to the chart of accounts.

    Args:
        conn: Open psycopg2 connection.
        data: Request body; see _ledger_fields.

    Returns:
        The new account's id.

    Raises:
        ValueError: If the body is invalid or the account type does not exist.
        AccountConflictError: If the code or description is already used.
        psycopg2.DatabaseError: If the insert fails.

    Example:
        >>> add_ledger_account(conn, {"account_code": "10201", "description": "Savings",
        ...                           "account_type": "asset", "open_date": "2024-01-01"})
        13
    """
    fields = _ledger_fields(data)
    cur = None
    try:
        cur = conn.cursor()
        cur.execute("SELECT account_type_id FROM books.account_type WHERE account_type = %s::varchar",
                    (fields["account_type"],))
        type_row = cur.fetchone()
        if type_row is None:
            raise ValueError(f"Unknown account type '{fields['account_type']}'")
        cur.execute(
            "INSERT INTO books.account (account_type_id, account_code, description, open_date, close_date) "
            "VALUES (%s::smallint, %s::char(10), %s::varchar, %s::date, %s::date) "
            "RETURNING account_id",
            (type_row[0], fields["account_code"], fields["description"], fields["open_date"], fields["close_date"])
        )
        account_id = cur.fetchone()[0]
        conn.commit()
        return account_id
    except psycopg2.errors.UniqueViolation as exc:
        conn.rollback()
        raise AccountConflictError("An account with that code or description already exists") from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def update_ledger_account(conn: "psycopg2.extensions.connection", account_id: int, data: Any) -> None:
    """
    Changes a ledger account. The type can only change while the account has no entries and is not
    linked to a bank account; a protected account keeps its code, description and type.

    Args:
        conn: Open psycopg2 connection.
        account_id: Primary key of the account.
        data: Request body; see _ledger_fields.

    Returns:
        None

    Raises:
        ValueError: If the body is invalid or the account type does not exist.
        AccountNotFoundError: If the account does not exist.
        AccountConflictError: If a duplicate, protected or in-use rule is broken.
        psycopg2.DatabaseError: If the update fails.

    Example:
        >>> update_ledger_account(conn, 13, {"account_code": "10201", "description": "Savings account",
        ...                                  "account_type": "asset", "open_date": "2024-01-01"})
    """
    fields = _ledger_fields(data)
    current = get_ledger_account(conn, account_id)
    if current["is_protected"] and any(
            fields[key] != current[key] for key in ("account_code", "description", "account_type")):
        raise AccountConflictError(f"Account {account_id} is built in: its code, description and type cannot change")
    if fields["account_type"] != current["account_type"] and (
            current["transaction_count"] > 0 or current["is_linked_to_bank_account"]):
        raise AccountConflictError("The type of an account with entries or a bank account link cannot change")
    cur = None
    try:
        cur = conn.cursor()
        cur.execute("SELECT account_type_id FROM books.account_type WHERE account_type = %s::varchar",
                    (fields["account_type"],))
        type_row = cur.fetchone()
        if type_row is None:
            raise ValueError(f"Unknown account type '{fields['account_type']}'")
        cur.execute(
            "UPDATE books.account SET account_type_id = %s::smallint, account_code = %s::char(10), "
            "description = %s::varchar, open_date = %s::date, close_date = %s::date WHERE account_id = %s::int",
            (type_row[0], fields["account_code"], fields["description"], fields["open_date"],
             fields["close_date"], account_id)
        )
        conn.commit()
    except psycopg2.errors.UniqueViolation as exc:
        conn.rollback()
        raise AccountConflictError("An account with that code or description already exists") from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def delete_ledger_account(conn: "psycopg2.extensions.connection", account_id: int) -> None:
    """
    Deletes a ledger account that nothing uses.

    Args:
        conn: Open psycopg2 connection.
        account_id: Primary key of the account.

    Returns:
        None

    Raises:
        AccountNotFoundError: If the account does not exist.
        AccountConflictError: If the account is protected or still used by entries, bank accounts or rules.
        psycopg2.DatabaseError: If the delete fails.

    Example:
        >>> delete_ledger_account(conn, 13)
    """
    current = get_ledger_account(conn, account_id)
    if current["is_protected"]:
        raise AccountConflictError(f"Account {account_id} is built in and cannot be deleted")
    cur = None
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM books.account WHERE account_id = %s::int", (account_id,))
        conn.commit()
    except psycopg2.errors.ForeignKeyViolation as exc:
        conn.rollback()
        raise AccountConflictError(
            f"Account {account_id} is in use (entries, bank account link, rules or debt setup) and cannot be deleted"
        ) from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def get_bank_account(conn: "psycopg2.extensions.connection", bank_account_id: int) -> dict:
    """
    Reads one bank account with its default ledger account and usage.

    Args:
        conn: Open psycopg2 connection.
        bank_account_id: Primary key of the bank account.

    Returns:
        Dict of bank_account_id, description, account_type, bank (its name), open_date, close_date, external_friendly_name,
        external_unique_identifier, ledger_account_id, ledger_account_code, ledger_account (its description) and
        transaction_count. The ledger account values are None when the bank account has no default link.

    Raises:
        AccountNotFoundError: If the bank account does not exist.
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> get_bank_account(conn, 1)["account_type"]
        'cash'
    """
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT a.bank_account_id, a.description, t.bank_account_type, a.open_date, a.close_date, "
            "a.external_friendly_name, a.external_unique_identifier, "
            "la.account_id, "
            "(SELECT COUNT(*) FROM books.general_ledger AS gl WHERE gl.bank_account_id = a.bank_account_id), "
            "b.bank, RTRIM(la.account_code), la.description "
            "FROM bank.account AS a "
            "INNER JOIN bank.account_type AS t ON t.bank_account_type_id = a.bank_account_type_id "
            "INNER JOIN bank.bank AS b ON b.bank_id = a.bank_id "
            "LEFT JOIN books.account AS la ON la.account_id = "
            "  (SELECT l.account_id FROM bank.bank_account_gl_account_link AS l "
            "   WHERE l.bank_account_id = a.bank_account_id AND l.is_default ORDER BY l.account_id LIMIT 1) "
            "WHERE a.bank_account_id = %s::int",
            (bank_account_id,)
        )
        row = cur.fetchone()
        if row is None:
            raise AccountNotFoundError(f"Bank account {bank_account_id} not found")
        return {"bank_account_id": row[0], "description": row[1], "account_type": row[2], "bank": row[9],
                "open_date": row[3].isoformat(), "close_date": row[4].isoformat(),
                "external_friendly_name": row[5], "external_unique_identifier": row[6],
                "ledger_account_id": row[7], "ledger_account_code": row[10], "ledger_account": row[11],
                "transaction_count": row[8]}
    except psycopg2.DatabaseError:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def add_bank_account(conn: "psycopg2.extensions.connection", data: Any) -> int:
    """
    Adds a bank account together with its ledger account, default link and optional opening balance.

    This uses the same code as the bank-accounts.json default data, so the two always create the same
    rows. The opening balance is posted dated on the open date against Opening Balance Equity. A ledger
    account code that already exists is reused unchanged when no bank account uses it, it is not built in and its
    type matches (for example the shipped Mortgage liability for a debt account); otherwise it is a conflict.

    Args:
        conn: Open psycopg2 connection.
        data: Request body: description, account_type (cash, debt or credit), bank (a name from Setup > Banks),
            open_date, optional close_date,
            external_friendly_name, external_unique_identifier, ledger_account_code, optional
            ledger_account_description (defaults to the description), ledger_account_type (asset or
            liability; defaults by account type) and opening_balance (as the bank shows it; default 0).

    Returns:
        The new bank account's id.

    Raises:
        ValueError: If the body is invalid, or an opening balance is given but Opening Balance Equity is missing.
        AccountConflictError: If the description, a ledger account that cannot be reused, or an external value is used.
        psycopg2.DatabaseError: If a statement fails. Nothing is saved.

    Example:
        >>> add_bank_account(conn, {"description": "Tractor Bank Savings", "account_type": "cash", "bank": "anz",
        ...                         "open_date": "2024-01-01", "ledger_account_code": "10102",
        ...                         "opening_balance": 500})
        4
    """
    body = _clean(data)
    entry = {
        "description": body.get("description"),
        "type": body.get("account_type"),
        "bank": body.get("bank"),
        "openDate": body.get("open_date"),
        "closeDate": body.get("close_date"),
        "externalFriendlyName": body.get("external_friendly_name"),
        "externalUniqueIdentifier": body.get("external_unique_identifier"),
        "openingBalance": body.get("opening_balance"),
        "ledgerAccount": {key: value for key, value in (
            ("accountCode", body.get("ledger_account_code")),
            ("description", body.get("ledger_account_description")),
            ("accountType", body.get("ledger_account_type"))) if value is not None},
    }
    config = bank_config.parse_bank_config({"bankAccounts": [{k: v for k, v in entry.items() if v is not None}]})[0]
    ledger = config.ledger_account
    cur = None
    try:
        cur = conn.cursor()
        # The seeding code skips what already exists; the app must report it instead
        cur.execute("SELECT 1 FROM bank.account WHERE description = %s::varchar", (config.description,))
        if cur.fetchone():
            raise AccountConflictError(f"A bank account named '{config.description}' already exists")
        # An unused chart account with this code (for example the shipped Mortgage liability) is reused unchanged,
        # exactly as the default data does; anything else with the code or the description is a conflict
        cur.execute(
            "SELECT a.description, t.account_type, "
            "(EXISTS (SELECT 1 FROM bank.bank_account_gl_account_link AS l WHERE l.account_id = a.account_id) "
            " OR EXISTS (SELECT 1 FROM books.system_account AS sa WHERE sa.account_id = a.account_id)) "
            "FROM books.account AS a INNER JOIN books.account_type AS t ON t.account_type_id = a.account_type_id "
            "WHERE a.account_code = %s::char(10)",
            (ledger.account_code,))
        existing = cur.fetchone()
        if existing is not None:
            existing_description, existing_type, is_linked = existing
            if is_linked or existing_description in PROTECTED_LEDGER_DESCRIPTIONS:
                raise AccountConflictError(
                    f"Ledger account '{ledger.account_code}' ({existing_description}) is built in or already belongs to another bank account")
            if existing_type != ledger.account_type:
                raise AccountConflictError(
                    f"Ledger account '{ledger.account_code}' ({existing_description}) is a {existing_type} account, "
                    f"but this bank account's ledger account would be a {ledger.account_type} account")
        else:
            cur.execute("SELECT 1 FROM books.account WHERE description = %s::varchar", (ledger.description,))
            if cur.fetchone():
                raise AccountConflictError(f"A ledger account named '{ledger.description}' already exists")
        bank_config.insert_missing_bank_accounts(cur, [config])
        cur.execute("SELECT bank_account_id FROM bank.account WHERE description = %s::varchar", (config.description,))
        bank_account_id = cur.fetchone()[0]
        conn.commit()
        return bank_account_id
    except psycopg2.errors.NotNullViolation as exc:
        conn.rollback()
        raise ValueError(f"Unknown bank '{config.bank}'; add it under Setup > Banks first") from exc
    except psycopg2.errors.UniqueViolation as exc:
        conn.rollback()
        raise AccountConflictError("The external friendly name or unique identifier is already used") from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def update_bank_account(conn: "psycopg2.extensions.connection", bank_account_id: int, data: Any) -> None:
    """
    Changes a bank account's bank, description, dates and external identifiers. Its type cannot change;
    close an account by giving it a close date.

    Args:
        conn: Open psycopg2 connection.
        bank_account_id: Primary key of the bank account.
        data: Request body: description, open_date, optional close_date, optional bank (a name from Setup > Banks;
            kept when omitted), external_friendly_name and
            external_unique_identifier (blank clears them).

    Returns:
        None

    Raises:
        ValueError: If the body is invalid or the bank is unknown.
        AccountNotFoundError: If the bank account does not exist.
        AccountConflictError: If the description or an external value is used by another account.
        psycopg2.DatabaseError: If the update fails.

    Example:
        >>> update_bank_account(conn, 4, {"description": "Tractor Bank Savings", "open_date": "2024-01-01",
        ...                               "close_date": "2025-06-30"})
    """
    entry = _clean(data)
    context = "bank account"
    description = text_field(entry, "description", context, _MAX_DESCRIPTION_LENGTH)
    open_date = date_field(entry, "open_date", context)
    close_date = date_field(entry, "close_date", context, DEFAULT_CLOSE_DATE)
    if close_date < open_date:
        raise ValueError("close_date is before open_date.")
    friendly_name = text_field(entry, "external_friendly_name", context, 256, required=False)
    external_id = text_field(entry, "external_unique_identifier", context, 56, required=False)
    bank = text_field(entry, "bank", context, 50, required=False)
    get_bank_account(conn, bank_account_id)
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE bank.account SET description = %s::varchar, open_date = %s::date, close_date = %s::date, "
            "external_friendly_name = %s::varchar, external_unique_identifier = %s::varchar, "
            "bank_id = CASE WHEN %s::varchar IS NULL THEN bank_id "
            "ELSE (SELECT b.bank_id FROM bank.bank AS b WHERE b.bank = %s::varchar) END "
            "WHERE bank_account_id = %s::int",
            (description, open_date, close_date, friendly_name, external_id, bank, bank, bank_account_id)
        )
        conn.commit()
    except psycopg2.errors.NotNullViolation as exc:
        conn.rollback()
        raise ValueError(f"Unknown bank '{bank}'; add it under Setup > Banks first") from exc
    except psycopg2.errors.UniqueViolation as exc:
        conn.rollback()
        raise AccountConflictError(
            "A bank account with that description, external friendly name or unique identifier already exists") from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()
