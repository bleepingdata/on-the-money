"""
Module: otm.web.bank_transactions
Purpose: Splits a bank transaction between two accounts for the web app.

A split posts one bank transaction to two accounts on the non-bank side of its ledger entry, each with its own
amount, for example a 3,000.00 mortgage payment as 800.00 principal and 2,200.00 interest. Validation and posting
are done by the stored function books.set_bank_transaction_split; this module checks the request body before the
database is touched and maps the function's error codes to exceptions the routes can turn into HTTP statuses.
A split is removed with the single-account link's DELETE route, which hands the transaction back to the import rules.
"""
import logging
from decimal import Decimal
from typing import Any

import psycopg2
import psycopg2.errors

from otm.config.fields import amount_field
from otm.web.lookups import LookupNotFoundError

logger = logging.getLogger(__name__)

SPLIT_LINES = 2


class BankTransactionNotFoundError(LookupNotFoundError):
    """The bank transaction or one of the split accounts does not exist."""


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
