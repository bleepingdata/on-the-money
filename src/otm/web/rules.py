"""
Module: otm.web.rules
Purpose: Changes an existing import rule for the web app (the rules page's Edit action).

A rule is replaced as a whole through bank.save_import_rule: its type is kept, and its priority, matching
criteria and accounts come from the request, which takes the same fields as the POST /rules/<kind> routes.
Dates the request does not give are kept. Rules of a retired type, or that post to more than one debit and
credit account, cannot be edited here: delete and add them again.
"""
import logging
from datetime import date
from typing import Any, Optional

import psycopg2
import psycopg2.errors

from otm.config.rules_config import DEFAULT_IS_DEPOSIT, KIND_TO_TYPE, MATCH_FIELDS, TYPE_TO_KIND
from otm.web.lookups import LookupNotFoundError

logger = logging.getLogger(__name__)

# kind -> the request field that holds the rule's other account (a transfer may leave it blank)
ACCOUNT_FIELD = {
    "expense": "s_expense_account",
    "income": "s_income_account",
    "asset-purchase": "s_purchased_asset_account",
    "transfer-in": "s_cash_in_transit_account",
    "transfer-out": "s_cash_in_transit_account",
}
_TEXT_FIELDS = {param: length for param, length in MATCH_FIELDS.values()}


class RuleNotFoundError(LookupNotFoundError):
    """The import rule does not exist."""


def get_rule_kind(conn: "psycopg2.extensions.connection", rule_id: int) -> str:
    """
    Finds the kind of an editable rule ('expense', 'income', 'asset-purchase', 'transfer-in' or 'transfer-out').

    Args:
        conn: Open database connection.
        rule_id: The rule's primary key.

    Returns:
        The kind.

    Raises:
        RuleNotFoundError: If there is no such rule.
        ValueError: If the rule cannot be edited (a retired type, or more than one debit and credit account).
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> get_rule_kind(conn, 42)
        'expense'
    """
    cursor = conn.cursor()
    try:
        cursor.execute("select irt.import_rule_type, m.debit_account_id_2 is not null or m.credit_account_id_2 is not null "
                       "from bank.import_rule ir inner join bank.import_rule_type irt "
                       "on ir.import_rule_type_id = irt.import_rule_type_id "
                       "left join bank.import_rule_gl_matrix m on m.import_rule_id = ir.import_rule_id "
                       "where ir.import_rule_id = %s::int4", (rule_id,))
        row = cursor.fetchone()
    finally:
        cursor.close()
        conn.rollback()  # a read: end the transaction
    if row is None:
        raise RuleNotFoundError(f"Import rule {rule_id} does not exist")
    kind = TYPE_TO_KIND.get(row[0])
    if kind is None:
        raise ValueError(f"Rules of type '{row[0]}' cannot be edited; delete the rule and add it again")
    if row[1]:
        raise ValueError("A rule that posts to more than one debit and credit account cannot be edited; "
                         "delete the rule and add it again")
    return kind


def _text(body: dict, key: str, max_length: int) -> Optional[str]:
    """Reads an optional text field, treating blank as not given."""
    value = body.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError(f"{key} must be text")
    if len(value) > max_length:
        raise ValueError(f"{key} is longer than {max_length} characters")
    return value


def _date(body: dict, key: str) -> Optional[date]:
    """Reads an optional ISO date field."""
    value = body.get(key)
    if value is None or value == "":
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ValueError(f"{key} must be a date in YYYY-MM-DD format") from exc


def update_rule(conn: "psycopg2.extensions.connection", rule_id: int, body: Any) -> None:
    """
    Replaces an existing rule's priority, matching criteria and accounts, and commits.

    Args:
        conn: Open database connection.
        rule_id: The rule's primary key.
        body: The decoded JSON request: the account field of the rule's kind (see ACCOUNT_FIELD; optional for a
            transfer), ``s_cash_account`` (optional: blank means any, the ledger account of each transaction's own bank account), ``n_priority``, ``b_is_deposit`` (not for asset purchases and
            transfers, which fix the direction), the ``s_*`` matching fields of POST /rules/<kind>, and optional
            ``d_start_date`` and ``d_end_date`` (kept from the rule when not given).

    Returns:
        None

    Raises:
        ValueError: If the body or the rule is invalid, or an account named cannot be found.
        RuleNotFoundError: If there is no such rule.
        psycopg2.DatabaseError: If the update fails; the transaction is rolled back.

    Example:
        >>> update_rule(conn, 42, {"s_expense_account": "Groceries", "s_cash_account": "Cash", "n_priority": 5})
    """
    if not isinstance(body, dict):
        raise ValueError("Body must be a JSON object")
    kind = get_rule_kind(conn, rule_id)

    cash_account = _text(body, "s_cash_account", 50)
    account = _text(body, ACCOUNT_FIELD[kind], 50)
    if account is None and not kind.startswith("transfer"):
        raise ValueError(f"{ACCOUNT_FIELD[kind]} is required")
    priority = body.get("n_priority", 0)
    if isinstance(priority, bool) or not isinstance(priority, int) or not -32768 <= priority <= 32767:
        raise ValueError("n_priority must be a whole number from -32768 to 32767")
    is_deposit = body.get("b_is_deposit", DEFAULT_IS_DEPOSIT[kind])
    if is_deposit is not None and not isinstance(is_deposit, bool):
        raise ValueError("b_is_deposit must be true, false or null")

    params = {param: _text(body, param, length) for param, length in _TEXT_FIELDS.items()}
    params.update({"rule_id": rule_id, "rule_type": KIND_TO_TYPE[kind],
                   "cash_account": cash_account, "account": account, "priority": priority, "is_deposit": is_deposit,
                   "start_date": _date(body, "d_start_date"), "end_date": _date(body, "d_end_date")})

    cursor = None
    try:
        cursor = conn.cursor()
        # Dates the request leaves out stay as they are
        cursor.execute("select start_date, end_date from bank.import_rule where import_rule_id = %(rule_id)s::int4", params)
        current_start, current_end = cursor.fetchone()
        params["start_date"] = params["start_date"] or current_start
        params["end_date"] = params["end_date"] or current_end
        cursor.execute("""
            select bank.save_import_rule(
                s_import_rule_type := %(rule_type)s::varchar, s_cash_account := %(cash_account)s::varchar,
                s_account := %(account)s::varchar, n_priority := %(priority)s::int2,
                n_import_rule_id := %(rule_id)s::int4, d_start_date := %(start_date)s::date,
                d_end_date := %(end_date)s::date, s_bank_account := %(s_bank_account)s::varchar,
                b_is_deposit := %(is_deposit)s::boolean, s_type := %(s_type)s::varchar,
                s_other_party_bank_account_number := %(s_other_party_bank_account_number)s::varchar,
                s_details := %(s_details)s::varchar, s_particulars := %(s_particulars)s::varchar,
                s_code := %(s_code)s::varchar, s_reference := %(s_reference)s::varchar,
                s_ofx_name := %(s_ofx_name)s::varchar, s_ofx_memo := %(s_ofx_memo)s::varchar,
                s_wildcard_field := %(s_wildcard_field)s::varchar,
                s_bank_account_type := %(s_bank_account_type)s::varchar)""", params)
        conn.commit()
    except psycopg2.errors.NoDataFound as exc:
        conn.rollback()
        raise RuleNotFoundError(exc.diag.message_primary) from exc
    except psycopg2.errors.RaiseException as exc:
        # The function's own validation (an account that does not exist, for example)
        conn.rollback()
        raise ValueError(exc.diag.message_primary) from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cursor:
            cursor.close()
