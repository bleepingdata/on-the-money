"""
Module: otm.web.rule_suggestions
Purpose: Suggested import rules for the web app: lists the wildcard rules that bank.suggest_import_rules derives from
transactions the user linked by hand, and accepts or rejects one suggestion at a time.

Accepting makes a low-priority wildcard rule with no cash account (any bank account's own ledger account), limited to the
bank account, the bank account type or nothing, as suggested. Rejecting remembers the pattern for that account so it is
not suggested again.
"""
import logging
from typing import Any, Mapping, Optional

import psycopg2
import psycopg2.errors

from otm.config.rules_config import DEFAULT_IS_DEPOSIT, KIND_TO_TYPE
from otm.web.lookups import LookupNotFoundError

logger = logging.getLogger(__name__)

# Below the rules the user makes by hand (0 and up) and above the shipped keyword rules' low end, like the starter rules
ACCEPTED_PRIORITY = -100
SUGGESTED_KINDS = ("expense", "income", "asset-purchase")
SCOPES = ("account", "type", "all")
MAX_PATTERN_LENGTH = 48  # the wildcard field holds 50 characters, two of them the % signs


class SuggestionAccountNotFoundError(LookupNotFoundError):
    """The account named by a suggestion does not exist."""


def _number(args: Mapping[str, str], key: str, default: float, cast: Any) -> Any:
    """Reads an optional numeric query parameter."""
    value = args.get(key)
    if value is None or value == "":
        return default
    try:
        return cast(value)
    except ValueError as exc:
        raise ValueError(f"{key} must be a number") from exc


def list_suggestions(conn: "psycopg2.extensions.connection", args: Mapping[str, str]) -> list[dict[str, Any]]:
    """
    Returns the suggested rules from bank.suggest_import_rules, best first.

    Args:
        conn: Open database connection.
        args: Query parameters: ``min_support`` (default 3) and ``limit`` (default 50, at most 200).

    Returns:
        One dict per suggestion: pattern, kind, account_id, account, scope, bank_account, bank_account_type, support,
        new_matches and examples.

    Raises:
        ValueError: If a parameter is not a number or is out of range.
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> list_suggestions(conn, {'min_support': '5'})[0]['pattern']
        'mcdonalds'
    """
    min_support = _number(args, "min_support", 3, int)
    limit = _number(args, "limit", 50, int)
    cursor = conn.cursor()
    try:
        cursor.execute("select wildcard_pattern, suggested_kind, target_account_id, target_account, rule_scope, "
                       "scope_bank_account, scope_bank_account_type, support_count, new_match_count, "
                       "example_descriptions from bank.suggest_import_rules(%s::int, %s::int)",
                       (min_support, limit))
        rows = cursor.fetchall()
    except psycopg2.errors.RaiseException as exc:
        # The function's own range checks
        conn.rollback()
        raise ValueError(exc.diag.message_primary) from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
    conn.rollback()  # a read: end the transaction
    return [{"pattern": row[0], "kind": row[1], "account_id": row[2], "account": row[3], "scope": row[4],
             "bank_account": row[5], "bank_account_type": row[6], "support": row[7],
             "new_matches": row[8], "examples": row[9]} for row in rows]


def _text(body: dict, key: str, max_length: int, required: bool = True) -> Optional[str]:
    """Reads a text field of the request body."""
    value = body.get(key)
    if value is None or value == "":
        if required:
            raise ValueError(f"{key} is required")
        return None
    if not isinstance(value, str):
        raise ValueError(f"{key} must be text")
    if len(value) > max_length:
        raise ValueError(f"{key} is longer than {max_length} characters")
    return value


def accept_suggestion(conn: "psycopg2.extensions.connection", body: Any) -> dict[str, Any]:
    """
    Makes the wildcard rule a suggestion describes, and optionally runs the rules so existing transactions follow it.

    Args:
        conn: Open database connection.
        body: JSON object { pattern (str), kind (expense, income or asset-purchase), account (str, the target account),
            scope (account, type or all), bank_account (str, for scope account), bank_account_type (str, for scope type),
            run_rules (bool, optional, default false) }.

    Returns:
        { "message": str, "created": bool, "count": int or None } where count is the transactions the rules reposted.

    Raises:
        ValueError: If the body is invalid or the database refuses the rule.
        psycopg2.DatabaseError: If a statement fails; the transaction is rolled back.

    Example:
        >>> accept_suggestion(conn, {"pattern": "countdown", "kind": "expense", "account": "Groceries", "scope": "all"})
    """
    if not isinstance(body, dict):
        raise ValueError("Body must be a JSON object")
    pattern = _text(body, "pattern", MAX_PATTERN_LENGTH)
    kind = _text(body, "kind", 20)
    if kind not in SUGGESTED_KINDS:
        raise ValueError(f"kind must be one of {', '.join(SUGGESTED_KINDS)}")
    account = _text(body, "account", 50)
    scope = _text(body, "scope", 10)
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {', '.join(SCOPES)}")
    bank_account = _text(body, "bank_account", 50, required=scope == "account") if scope == "account" else None
    bank_account_type = _text(body, "bank_account_type", 50, required=scope == "type") if scope == "type" else None
    run_rules = body.get("run_rules", False)
    if not isinstance(run_rules, bool):
        raise ValueError("run_rules must be true or false")

    cursor = None
    try:
        cursor = conn.cursor()
        cursor.execute("""
            select bank.insert_missing_import_rule(
                s_import_rule_type := %(rule_type)s::varchar, s_cash_account := NULL::varchar,
                s_account := %(account)s::varchar, n_priority := %(priority)s::int2,
                s_bank_account := %(bank_account)s::varchar, b_is_deposit := %(is_deposit)s::boolean,
                s_wildcard_field := %(wildcard)s::varchar, s_bank_account_type := %(bank_account_type)s::varchar)""",
                       {"rule_type": KIND_TO_TYPE[kind], "account": account, "priority": ACCEPTED_PRIORITY,
                        "bank_account": bank_account, "is_deposit": DEFAULT_IS_DEPOSIT[kind],
                        "wildcard": f"%{pattern}%", "bank_account_type": bank_account_type})
        created = cursor.fetchone()[0] is not None
        count = None
        if run_rules:
            cursor.execute("select books.apply_import_rules()")
            count = cursor.fetchone()[0]
        conn.commit()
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
    message = "Rule added successfully" if created else "A rule with that pattern and scope already exists"
    if count is not None:
        message += f". Import rules applied to {count} transactions"
    return {"message": message, "created": created, "count": count}


def reject_suggestion(conn: "psycopg2.extensions.connection", body: Any) -> dict[str, Any]:
    """
    Remembers that a suggested pattern is not wanted for an account, so it is not suggested again.

    Args:
        conn: Open database connection.
        body: JSON object { pattern (str), account (str, the target account) }.

    Returns:
        { "message": str }.

    Raises:
        ValueError: If the body is invalid.
        SuggestionAccountNotFoundError: If the account does not exist.
        psycopg2.DatabaseError: If a statement fails; the transaction is rolled back.

    Example:
        >>> reject_suggestion(conn, {"pattern": "mobile", "account": "Groceries"})
    """
    if not isinstance(body, dict):
        raise ValueError("Body must be a JSON object")
    pattern = _text(body, "pattern", MAX_PATTERN_LENGTH)
    account = _text(body, "account", 50)
    cursor = None
    try:
        cursor = conn.cursor()
        cursor.execute("insert into bank.rejected_rule_suggestion (wildcard_pattern, account_id) "
                       "select %s::varchar, a.account_id from books.account as a where a.description = %s::varchar "
                       "on conflict do nothing returning 1", (pattern, account))
        found = cursor.fetchone() is not None
        if not found:
            cursor.execute("select 1 from books.account where description = %s::varchar", (account,))
            if cursor.fetchone() is None:
                conn.rollback()
                raise SuggestionAccountNotFoundError(f"Account {account} cannot be found")
        conn.commit()
    except SuggestionAccountNotFoundError:
        raise
    except Exception:
        conn.rollback()
        raise
    finally:
        if cursor:
            cursor.close()
    return {"message": "Suggestion rejected"}
