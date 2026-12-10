"""
Module: otm.web.bank_transactions
Purpose: Splits a bank transaction between two accounts, links the two sides of a transfer between the user's own
bank accounts, and searches bank transactions, for the web app.

A split posts one bank transaction to two accounts on the non-bank side of its ledger entry, each with its own
amount, for example a 3,000.00 mortgage payment as 800.00 principal and 2,200.00 interest. Validation and posting
are done by the stored function books.set_bank_transaction_split; this module checks the request body before the
database is touched and maps the function's error codes to exceptions the routes can turn into HTTP statuses.
A split is removed with the single-account link's DELETE route, which hands the transaction back to the import rules.

A transfer link ties a withdrawal in one bank account to the matching deposit in another (same amount, opposite
sign, within 3 days, and at least one of the two posted to the Cash in Transit system account, or both uncategorised).
Linking posts a side that is uncategorised to Cash in Transit, so the transfer is in the ledger. The stored functions
bank.link_transfer_transactions, bank.unlink_transfer_transaction, bank.get_transfer_link_candidates and
bank.auto_link_transfer_transactions hold the rules; this module validates the body and maps their error codes.

A search finds transactions by description words and/or amount through bank.search_bank_transactions, in one bank
account or all of them; this module validates the query parameters first.
"""
import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Mapping, Optional

import psycopg2
import psycopg2.errors

from otm.config.fields import amount_field, date_field
from otm.web.lookups import LookupNotFoundError

logger = logging.getLogger(__name__)

SPLIT_LINES = 2
SEARCH_DEFAULT_LIMIT = 100
SEARCH_MAX_LIMIT = 500
# Matches bank.transaction text columns; longer text cannot match anything and only bloats the query
SEARCH_MAX_TEXT_LENGTH = 255


class BankTransactionNotFoundError(LookupNotFoundError):
    """The bank transaction or one of the split accounts does not exist."""


def _run_transfer_link_call(conn: "psycopg2.extensions.connection", sql: str, params: tuple,
                            fetch: bool = False) -> Any:
    """
    Runs one stored-function call for a transfer link, commits it and maps the database's refusals.

    Args:
        conn: Open psycopg2 connection.
        sql: The statement, with explicit parameter casts.
        params: Its parameters.
        fetch: True to return all rows, False to return nothing.

    Returns:
        The fetched rows when fetch is True, otherwise None.

    Raises:
        BankTransactionNotFoundError: If a transaction does not exist (SQLSTATE P0002).
        ValueError: If the pair breaks a linking rule (SQLSTATE 22023); the message names the rule.
        psycopg2.DatabaseError: If the call fails for any other reason.

    Example:
        >>> _run_transfer_link_call(conn, "SELECT bank.unlink_transfer_transaction(%s::int8)", (12345,))
    """
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        rows = cur.fetchall() if fetch else None
        conn.commit()
        return rows
    except psycopg2.errors.NoDataFound as exc:
        conn.rollback()
        raise BankTransactionNotFoundError(exc.diag.message_primary) from exc
    except psycopg2.errors.InvalidParameterValue as exc:
        conn.rollback()
        raise ValueError(" ".join(part for part in (exc.diag.message_primary, exc.diag.message_hint) if part)) from exc
    except psycopg2.errors.ObjectNotInPrerequisiteState as exc:
        # No Cash in Transit account is chosen yet, which the hint explains how to fix
        conn.rollback()
        raise ValueError(" ".join(part for part in (exc.diag.message_primary, exc.diag.message_hint) if part)) from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def parse_linked_transaction_id(data: Any) -> int:
    """
    Validates the body of a request that links two transactions.

    Args:
        data: The decoded request body: { linked_transaction_id (int) }.

    Returns:
        The id of the transaction to link to.

    Raises:
        ValueError: If the body is not an object or linked_transaction_id is not a positive integer.

    Example:
        >>> parse_linked_transaction_id({"linked_transaction_id": 12390})
        12390
    """
    if not isinstance(data, dict):
        raise ValueError("Body must be a JSON object")
    linked_id = data.get("linked_transaction_id")
    # bool is an int subclass, so reject it explicitly
    if isinstance(linked_id, bool) or not isinstance(linked_id, int) or linked_id < 1:
        raise ValueError("'linked_transaction_id' must be a positive integer.")
    return linked_id


def link_transfer(conn: "psycopg2.extensions.connection", transaction_id: int, data: Any) -> int:
    """
    Links two bank transactions as the two sides of a transfer through bank.link_transfer_transactions, which also
    posts a side that is uncategorised to Cash in Transit.

    Args:
        conn: Open psycopg2 connection.
        transaction_id: Primary key of one transaction.
        data: Request body; see parse_linked_transaction_id.

    Returns:
        How many of the two transactions were moved to Cash in Transit (0, 1 or 2).

    Raises:
        ValueError: If the body is invalid, or the pair breaks a rule (same bank account, amounts that are not
            equal and opposite, more than 3 days apart, neither posted to Cash in Transit and not both
            uncategorised, or either already linked), or no Cash in Transit account is chosen; the message names
            the rule and the fix.
        BankTransactionNotFoundError: If either transaction does not exist.
        psycopg2.DatabaseError: If the insert fails.

    Example:
        >>> link_transfer(conn, 12345, {"linked_transaction_id": 12390})
        1
    """
    linked_id = parse_linked_transaction_id(data)
    rows = _run_transfer_link_call(conn, "SELECT bank.link_transfer_transactions(%s::int8, %s::int8, FALSE)",
                                   (transaction_id, linked_id), fetch=True)
    return rows[0][0]


def unlink_transfer(conn: "psycopg2.extensions.connection", transaction_id: int) -> None:
    """
    Removes a bank transaction's transfer link through bank.unlink_transfer_transaction.

    The accounts the two transactions were posted to are left as they are.

    Args:
        conn: Open psycopg2 connection.
        transaction_id: Primary key of either transaction of the pair.

    Returns:
        None; nothing happens when the transaction has no link.

    Raises:
        BankTransactionNotFoundError: If the transaction does not exist.
        psycopg2.DatabaseError: If the delete fails.

    Example:
        >>> unlink_transfer(conn, 12345)
    """
    _run_transfer_link_call(conn, "SELECT bank.unlink_transfer_transaction(%s::int8)", (transaction_id,))


def transfer_link_candidates(conn: "psycopg2.extensions.connection", transaction_id: int) -> list[dict[str, Any]]:
    """
    Lists the transactions that could be the other side of a transfer, through bank.get_transfer_link_candidates.

    Args:
        conn: Open psycopg2 connection.
        transaction_id: Primary key of the transaction to match.

    Returns:
        JSON-ready dicts, closest date first: transaction_id, bank_account_id, bank_account, transaction_date,
        amount, details, particulars, code, reference, ofx_name, ofx_memo and day_difference. Empty when the
        transaction is already linked or nothing matches.

    Raises:
        BankTransactionNotFoundError: If the transaction does not exist.
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> transfer_link_candidates(conn, 12345)[0]['bank_account']
        'ANZ Savings'
    """
    rows = _run_transfer_link_call(
        conn,
        "SELECT transaction_id, bank_account_id, bank_account, transaction_date, amount, details, particulars, "
        "code, reference, ofx_name, ofx_memo, day_difference FROM bank.get_transfer_link_candidates(%s::int8)",
        (transaction_id,), fetch=True)
    return [{
        'transaction_id': row[0],
        'bank_account_id': row[1],
        'bank_account': row[2],
        'transaction_date': row[3].isoformat(),
        # numeric arrives as Decimal; JSON needs a float
        'amount': float(row[4]),
        'details': row[5],
        'particulars': row[6],
        'code': row[7],
        'reference': row[8],
        'ofx_name': row[9],
        'ofx_memo': row[10],
        'day_difference': row[11]
    } for row in rows]


def auto_link_transfers(conn: "psycopg2.extensions.connection") -> tuple[int, int]:
    """
    Links every unambiguous transfer pair through bank.auto_link_transfer_transactions, posting the
    uncategorised side of each pair to Cash in Transit.

    Args:
        conn: Open psycopg2 connection.

    Returns:
        (pairs linked, transactions moved to Cash in Transit).

    Raises:
        ValueError: If no Cash in Transit account is chosen yet.
        psycopg2.DatabaseError: If the call fails.

    Example:
        >>> auto_link_transfers(conn)
        (3, 4)
    """
    rows = _run_transfer_link_call(
        conn, "SELECT linked_count, posted_count FROM bank.auto_link_transfer_transactions()", (), fetch=True)
    return rows[0][0], rows[0][1]


def parse_split(data: Any) -> list[tuple[int, Decimal]]:
    """
    Validates a split request body.

    Args:
        data: The decoded request body: lines, a list of exactly two { account_id, amount } objects with
            positive amounts and different accounts.

    Returns:
        The two (account_id, amount) pairs, in the order given.

    Raises:
        ValueError: If the body is not an object, there are not exactly two lines, an account id is not a positive
            integer, an amount is not a positive number with at most two decimal places, or both lines use the
            same account.

    Example:
        >>> parse_split({"lines": [{"account_id": 21, "amount": 800}, {"account_id": 54, "amount": 2200}]})
        [(21, Decimal('800')), (54, Decimal('2200'))]
    """
    if not isinstance(data, dict):
        raise ValueError("Body must be a JSON object")
    raw_lines = data.get("lines")
    if not isinstance(raw_lines, list) or len(raw_lines) != SPLIT_LINES:
        raise ValueError(f"'lines' must be a list of exactly {SPLIT_LINES} lines, each with an account_id and an amount.")
    lines = []
    for number, line in enumerate(raw_lines, start=1):
        context = f"split line {number}"
        if not isinstance(line, dict):
            raise ValueError(f"{context}: must be an object with account_id and amount.")
        account_id = line.get("account_id")
        # bool is an int subclass, so reject it explicitly
        if isinstance(account_id, bool) or not isinstance(account_id, int) or account_id < 1:
            raise ValueError(f"{context}: 'account_id' must be a positive integer.")
        amount = amount_field(line, "amount", context)
        if amount <= 0:
            raise ValueError(f"{context}: 'amount' must be greater than zero.")
        lines.append((account_id, amount))
    if lines[0][0] == lines[1][0]:
        raise ValueError("Both split lines use the same account; choose two different accounts.")
    return lines


def set_split(conn: "psycopg2.extensions.connection", transaction_id: int, data: Any) -> None:
    """
    Splits a bank transaction through books.set_bank_transaction_split and reposts its ledger entry.

    Args:
        conn: Open psycopg2 connection.
        transaction_id: Primary key of the bank transaction.
        data: Request body; see parse_split.

    Returns:
        None

    Raises:
        ValueError: If the body is invalid, or the database refuses the split (wrong account type, amounts that do
            not add up to the transaction, an unprocessed or zero-amount transaction).
        BankTransactionNotFoundError: If the transaction or an account does not exist.
        psycopg2.DatabaseError: If the update fails.

    Example:
        >>> set_split(conn, 12345, {"lines": [{"account_id": 21, "amount": 800},
        ...                                   {"account_id": 54, "amount": 2200}]})
    """
    (account_id_1, amount_1), (account_id_2, amount_2) = parse_split(data)
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT books.set_bank_transaction_split(%s::int8, %s::int4, %s::numeric, %s::int4, %s::numeric)",
            (transaction_id, account_id_1, amount_1, account_id_2, amount_2)
        )
        conn.commit()
    except psycopg2.errors.NoDataFound as exc:
        conn.rollback()
        raise BankTransactionNotFoundError(exc.diag.message_primary) from exc
    except psycopg2.errors.InvalidParameterValue as exc:
        conn.rollback()
        raise ValueError(exc.diag.message_primary) from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


@dataclass(frozen=True)
class SearchCriteria:
    """
    A validated transaction search.

    Attributes:
        text: Words to find in the description, or None.
        amount_min: Smallest amount by size, or None.
        amount_max: Largest amount by size, or None.
        from_date: Earliest processed date (transaction date when not processed), or None.
        to_date: Latest processed date (transaction date when not processed), or None.
        bank_account_id: Bank account to search, or None for every account.
        limit: Maximum rows to return.
        offset: Rows to skip.

    Example:
        >>> SearchCriteria('countdown', None, None, None, None, None, 100, 0).limit
        100
    """
    text: Optional[str]
    amount_min: Optional[Decimal]
    amount_max: Optional[Decimal]
    from_date: Optional[date]
    to_date: Optional[date]
    bank_account_id: Optional[int]
    limit: int
    offset: int


def _integer_arg(args: Mapping[str, str], key: str, default: Optional[int]) -> Optional[int]:
    """
    Reads an integer query parameter.

    Args:
        args: The query parameters.
        key: Parameter name.
        default: Value used when the parameter is absent or blank.

    Returns:
        The parameter as an int, or default when absent.

    Raises:
        ValueError: If the value is not an integer.

    Example:
        >>> _integer_arg({'limit': '50'}, 'limit', 100)
        50
    """
    raw = (args.get(key) or '').strip()
    if raw == '':
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"'{key}' must be a whole number, got '{raw}'.") from exc


def parse_search(args: Mapping[str, str]) -> SearchCriteria:
    """
    Validates the query parameters of a transaction search.

    Args:
        args: The query parameters: q (words to find in the description), amount_min and amount_max (by size,
            so a withdrawal of -45.20 matches 45.20), from and to (YYYY-MM-DD), bank_account_id, limit and offset.
            Blank values count as absent.

    Returns:
        The validated criteria.

    Raises:
        ValueError: If a value is malformed or out of range, the amount or date range is back to front, the text
            is too long, or none of q, amount_min and amount_max is given.

    Example:
        >>> parse_search({'q': 'countdown', 'amount_min': '10'}).amount_min
        Decimal('10')
    """
    context = "search"
    text = (args.get('q') or '').strip() or None
    if text is not None and len(text) > SEARCH_MAX_TEXT_LENGTH:
        raise ValueError(f"{context}: 'q' is longer than {SEARCH_MAX_TEXT_LENGTH} characters.")

    amounts: dict[str, Optional[Decimal]] = {}
    for key in ('amount_min', 'amount_max'):
        raw = (args.get(key) or '').strip()
        amounts[key] = amount_field({key: raw}, key, context) if raw else None
        if amounts[key] is not None and amounts[key] < 0:
            raise ValueError(f"{context}: '{key}' must be 0 or more; amounts are compared by size, ignoring the sign.")
    amount_min, amount_max = amounts['amount_min'], amounts['amount_max']
    if amount_min is not None and amount_max is not None and amount_min > amount_max:
        raise ValueError(f"{context}: 'amount_min' is more than 'amount_max'.")

    dates: dict[str, Optional[date]] = {}
    for key in ('from', 'to'):
        raw = (args.get(key) or '').strip()
        dates[key] = date_field({key: raw}, key, context) if raw else None
    from_date, to_date = dates['from'], dates['to']
    if from_date is not None and to_date is not None and from_date > to_date:
        raise ValueError(f"{context}: 'from' is after 'to'.")

    if text is None and amount_min is None and amount_max is None:
        raise ValueError("Enter some text to find in the description, or an amount or range of amounts.")

    bank_account_id = _integer_arg(args, 'bank_account_id', None)
    if bank_account_id is not None and bank_account_id < 1:
        raise ValueError(f"{context}: 'bank_account_id' must be a positive integer.")
    limit = _integer_arg(args, 'limit', SEARCH_DEFAULT_LIMIT)
    offset = _integer_arg(args, 'offset', 0)
    if not 1 <= limit <= SEARCH_MAX_LIMIT or offset < 0:
        raise ValueError(f"{context}: 'limit' must be 1 to {SEARCH_MAX_LIMIT} and 'offset' must be 0 or more.")
    return SearchCriteria(text, amount_min, amount_max, from_date, to_date, bank_account_id, limit, offset)


def search_transactions(conn: "psycopg2.extensions.connection", args: Mapping[str, str]) -> list[dict[str, Any]]:
    """
    Finds bank transactions through bank.search_bank_transactions.

    Args:
        conn: Open psycopg2 connection.
        args: The query parameters; see parse_search.

    Returns:
        The matching transactions, newest first, as JSON-ready dicts. Every row carries total_count, the number of
        matches before paging.

    Raises:
        ValueError: If the parameters are invalid.
        BankTransactionNotFoundError: If bank_account_id does not exist.
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> search_transactions(conn, {'q': 'countdown', 'amount_min': '10', 'amount_max': '50'})[0]['bank_account']
        'ANZ Cheque'
    """
    criteria = parse_search(args)
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT transaction_id, bank_account_id, bank_account, transaction_date, processed_date, amount, "
            "transaction_type, details, particulars, code, reference, ofx_name, ofx_memo, "
            "other_party_bank_account_number, ledger_account, total_count "
            "FROM bank.search_bank_transactions("
            "%s::varchar, %s::numeric, %s::numeric, %s::date, %s::date, %s::int, %s::int, %s::int)",
            (criteria.text, criteria.amount_min, criteria.amount_max, criteria.from_date, criteria.to_date,
             criteria.bank_account_id, criteria.limit, criteria.offset)
        )
        rows = cur.fetchall()
        return [{
            'transaction_id': row[0],
            'bank_account_id': row[1],
            'bank_account': row[2],
            'transaction_date': row[3].isoformat(),
            'processed_date': row[4].isoformat() if row[4] else None,
            # numeric arrives as Decimal; JSON needs a float
            'amount': float(row[5]),
            'transaction_type': row[6],
            'details': row[7],
            'particulars': row[8],
            'code': row[9],
            'reference': row[10],
            'ofx_name': row[11],
            'ofx_memo': row[12],
            'other_party_bank_account_number': row[13],
            'ledger_account': row[14],
            'total_count': row[15]
        } for row in rows]
    except psycopg2.errors.NoDataFound as exc:
        conn.rollback()
        raise BankTransactionNotFoundError(exc.diag.message_primary) from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()
