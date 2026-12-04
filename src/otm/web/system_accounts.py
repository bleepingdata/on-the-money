"""
Module: otm.web.system_accounts
Purpose: Views and chooses the ledger accounts the app itself relies on (system accounts), for the web app.

A system account is a role the app needs an account for. Today there is one: ``cash_in_transit``, the asset
account that holds money that has left one of the user's bank accounts and not yet arrived in another. Import
rules for transfers post to it, and two transactions can only be linked as the two sides of a transfer when one of
them is posted to it. The choice is stored in books.system_account; books.set_system_account validates it and this
module checks the request first and maps the function's error codes to exceptions the routes can turn into HTTP
statuses.
"""
import logging
from typing import Any

import psycopg2
import psycopg2.errors

from otm.web.lookups import LookupNotFoundError

logger = logging.getLogger(__name__)

# role -> what the Setup page shows. Keep in step with books.get_system_accounts and books.set_system_account.
SYSTEM_ACCOUNT_ROLES = {
    "cash_in_transit": {
        "title": "Cash in Transit",
        "description": (
            "The asset account that holds money which has left one of your bank accounts and not yet arrived in "
            "another. Transfer rules post to it, and two bank transactions can only be linked as the two sides of "
            "a transfer when one of them is posted to it."),
        "account_type": "asset",
    },
}


class SystemAccountNotFoundError(LookupNotFoundError):
    """The system role or the chosen account does not exist."""


def list_system_accounts(conn: "psycopg2.extensions.connection") -> list[dict[str, Any]]:
    """
    Lists every system role with its title and the account chosen for it.

    Args:
        conn: Open psycopg2 connection.

    Returns:
        One dict per role: role, title, description, account_type (the type of account it needs), and account_id,
        account_code and account_description (all None when no account is chosen yet).

    Raises:
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> list_system_accounts(conn)[0]["account_description"]
        'Cash in Transit'
    """
    cur = None
    try:
        cur = conn.cursor()
        cur.execute("SELECT system_account_role, account_id, account_code, description FROM books.get_system_accounts()")
        rows = cur.fetchall()
        return [{
            "role": row[0],
            "title": SYSTEM_ACCOUNT_ROLES[row[0]]["title"],
            "description": SYSTEM_ACCOUNT_ROLES[row[0]]["description"],
            "account_type": SYSTEM_ACCOUNT_ROLES[row[0]]["account_type"],
            "account_id": row[1],
            "account_code": row[2],
            "account_description": row[3],
        } for row in rows]
    except psycopg2.DatabaseError:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def parse_account_id(data: Any) -> int:
    """
    Validates the body of a request that chooses a system account.

    Args:
        data: The decoded request body: { account_id (int) }.

    Returns:
        The account id.

    Raises:
        ValueError: If the body is not an object or account_id is not a positive integer.

    Example:
        >>> parse_account_id({"account_id": 7})
        7
    """
    if not isinstance(data, dict):
        raise ValueError("Body must be a JSON object")
    account_id = data.get("account_id")
    # bool is an int subclass, so reject it explicitly
    if isinstance(account_id, bool) or not isinstance(account_id, int) or account_id < 1:
        raise ValueError("'account_id' must be a positive integer.")
    return account_id


def set_system_account(conn: "psycopg2.extensions.connection", role: str, data: Any) -> None:
    """
    Chooses the ledger account for a system role through books.set_system_account.

    Args:
        conn: Open psycopg2 connection.
        role: The role, e.g. 'cash_in_transit'.
        data: Request body; see parse_account_id.

    Returns:
        None

    Raises:
        SystemAccountNotFoundError: If the role is unknown or the account does not exist.
        ValueError: If the body is invalid, or the account is the wrong kind (not an asset, or a bank account's own
            ledger account).
        psycopg2.DatabaseError: If the update fails.

    Example:
        >>> set_system_account(conn, "cash_in_transit", {"account_id": 42})
    """
    if role not in SYSTEM_ACCOUNT_ROLES:
        raise SystemAccountNotFoundError(f"Unknown system account: {role}")
    account_id = parse_account_id(data)
    cur = None
    try:
        cur = conn.cursor()
        cur.execute("SELECT books.set_system_account(%s::varchar, %s::int4)", (role, account_id))
        conn.commit()
    except psycopg2.errors.NoDataFound as exc:
        conn.rollback()
        raise SystemAccountNotFoundError(exc.diag.message_primary) from exc
    except psycopg2.errors.InvalidParameterValue as exc:
        conn.rollback()
        raise ValueError(" ".join(part for part in (exc.diag.message_primary, exc.diag.message_hint) if part)) from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()
