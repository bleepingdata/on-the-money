"""
Module: otm.web.journal
Purpose: Views, adds and deletes manual journal entries (GL type 1) for the web app.

A journal entry has one or two debit lines and one or two credit lines that balance. Posting, validation
and deletion are done by the stored functions books.insert_journal_entry_basic, books.get_journal_entries and
books.delete_journal_entry; this module checks the request body before the database is touched and maps the
functions' error codes to exceptions the routes can turn into HTTP statuses. Journal entries are not part of
fact_tbl.account_summary_by_month until the monthly population is run again.
"""
import logging
from decimal import Decimal
from typing import Any

import psycopg2
import psycopg2.errors

from otm.config.fields import amount_field, date_field, text_field
from otm.web.lookups import LookupNotFoundError

logger = logging.getLogger(__name__)

MAX_MEMO_LENGTH = 256
MAX_LINES_PER_SIDE = 2
MAX_PAGE_SIZE = 200
DEFAULT_PAGE_SIZE = 50


class JournalEntryNotFoundError(LookupNotFoundError):
    """The requested journal entry or one of its accounts does not exist."""


def _lines(data: dict, key: str) -> list[tuple[int, Decimal]]:
    """
    Reads the debit or credit lines of a journal entry body.

    Args:
        data: The request body.
        key: 'debits' or 'credits'.

    Returns:
        One (account_id, amount) pair per line, in the order given.

    Raises:
        ValueError: If there are no lines or too many, or a line has a bad account id or an amount that is not
            a positive number with at most two decimal places.

    Example:
        >>> _lines({"debits": [{"account_id": 21, "amount": 500}]}, "debits")
        [(21, Decimal('500'))]
    """
    raw_lines = data.get(key)
    if not isinstance(raw_lines, list) or not 1 <= len(raw_lines) <= MAX_LINES_PER_SIDE:
        raise ValueError(f"'{key}' must be a list of 1 to {MAX_LINES_PER_SIDE} lines, each with an account_id and an amount.")
    lines = []
    for number, line in enumerate(raw_lines, start=1):
        context = f"{key} line {number}"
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
    return lines


def parse_journal_entry(data: Any) -> dict:
    """
    Validates a journal entry request body.

    Args:
        data: The decoded request body: gl_date (YYYY-MM-DD), memo (max 256 characters), debits and credits (each
            a list of 1 or 2 { account_id, amount } lines).

    Returns:
        A dict with gl_date, memo, debits and credits (lists of (account_id, amount)).

    Raises:
        ValueError: If the body is not an object, a field is missing or invalid, or the debits and credits
            do not add up to the same total.

    Example:
        >>> parse_journal_entry({"gl_date": "2024-01-15", "memo": "Revalue shares",
        ...                      "debits": [{"account_id": 21, "amount": 500}],
        ...                      "credits": [{"account_id": 30, "amount": 500}]})["memo"]
        'Revalue shares'
    """
    if not isinstance(data, dict):
        raise ValueError("Body must be a JSON object")
    context = "journal entry"
    entry = {
        "gl_date": date_field(data, "gl_date", context),
        "memo": text_field(data, "memo", context, MAX_MEMO_LENGTH),
        "debits": _lines(data, "debits"),
        "credits": _lines(data, "credits"),
    }
    debit_total = sum(amount for _, amount in entry["debits"])
    credit_total = sum(amount for _, amount in entry["credits"])
    if debit_total != credit_total:
        raise ValueError(f"Debits ({debit_total}) do not equal credits ({credit_total}).")
    return entry


def add_journal_entry(conn: "psycopg2.extensions.connection", data: Any) -> int:
    """
    Posts a manual journal entry through books.insert_journal_entry_basic.

    Args:
        conn: Open psycopg2 connection.
        data: Request body; see parse_journal_entry.

    Returns:
        The gl_grouping_id of the new entry.

    Raises:
        ValueError: If the body is invalid, or the database refuses the entry (zero amounts, an unknown-type account).
        JournalEntryNotFoundError: If an account does not exist.
        psycopg2.DatabaseError: If the insert fails.

    Example:
        >>> add_journal_entry(conn, {"gl_date": "2024-01-15", "memo": "Revalue shares",
        ...                          "debits": [{"account_id": 21, "amount": 500}],
        ...                          "credits": [{"account_id": 30, "amount": 500}]})
        42
    """
    entry = parse_journal_entry(data)
    debits = entry["debits"] + [(None, None)] * (MAX_LINES_PER_SIDE - len(entry["debits"]))
    credits = entry["credits"] + [(None, None)] * (MAX_LINES_PER_SIDE - len(entry["credits"]))
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT books.insert_journal_entry_basic("
            "d_gl_date := %s::date, s_memo := %s::varchar, "
            "n_debit_account_id := %s::int4, n_debit_amount := %s::numeric, "
            "n_credit_account_id := %s::int4, n_credit_amount := %s::numeric, "
            "n_debit_account_id_2 := %s::int4, n_debit_amount_2 := %s::numeric, "
            "n_credit_account_id_2 := %s::int4, n_credit_amount_2 := %s::numeric)",
            (entry["gl_date"], entry["memo"], *debits[0], *credits[0], *debits[1], *credits[1])
        )
        grouping_id = cur.fetchone()[0]
        conn.commit()
        return grouping_id
    except psycopg2.errors.NoDataFound as exc:
        conn.rollback()
        raise JournalEntryNotFoundError(exc.diag.message_primary) from exc
    except psycopg2.errors.InvalidParameterValue as exc:
        conn.rollback()
        raise ValueError(exc.diag.message_primary) from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def list_journal_entries(conn: "psycopg2.extensions.connection", limit: int = DEFAULT_PAGE_SIZE,
                         offset: int = 0) -> list[dict]:
    """
    Lists manual journal entries, newest first, each with its lines.

    Args:
        conn: Open psycopg2 connection.
        limit: Entries to return, 1 to 200.
        offset: Entries to skip, 0 or more.

    Returns:
        One dict per entry: gl_grouping_id, gl_date (ISO), memo and lines, each line being account_id,
        account_code, account_description, debit_amount and credit_amount.

    Raises:
        ValueError: If limit or offset is out of range.
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> list_journal_entries(conn, 10)[0]["lines"][0]["account_description"]
        'Shares'
    """
    if not 1 <= limit <= MAX_PAGE_SIZE or offset < 0:
        raise ValueError(f"limit must be 1 to {MAX_PAGE_SIZE} and offset must be 0 or more.")
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT gl_grouping_id, gl_date, memo, account_id, account_code, account_description, "
            "debit_amount, credit_amount FROM books.get_journal_entries(%s::int, %s::int)",
            (limit, offset)
        )
        entries: dict[int, dict] = {}
        for row in cur.fetchall():
            entry = entries.setdefault(row[0], {"gl_grouping_id": row[0], "gl_date": row[1].isoformat(),
                                                "memo": row[2], "lines": []})
            # numeric arrives as Decimal; JSON needs a float
            entry["lines"].append({"account_id": row[3], "account_code": row[4], "account_description": row[5],
                                   "debit_amount": float(row[6]), "credit_amount": float(row[7])})
        return list(entries.values())
    finally:
        if cur:
            cur.close()


def delete_journal_entry(conn: "psycopg2.extensions.connection", grouping_id: int) -> None:
    """
    Deletes a manual journal entry through books.delete_journal_entry.

    Args:
        conn: Open psycopg2 connection.
        grouping_id: The gl_grouping_id of the entry.

    Returns:
        None

    Raises:
        JournalEntryNotFoundError: If there is no manual journal entry with that id (bank and system
            entries cannot be deleted here).
        psycopg2.DatabaseError: If the delete fails.

    Example:
        >>> delete_journal_entry(conn, 42)
    """
    cur = None
    try:
        cur = conn.cursor()
        cur.execute("SELECT books.delete_journal_entry(%s::int8)", (grouping_id,))
        conn.commit()
    except psycopg2.errors.NoDataFound as exc:
        conn.rollback()
        raise JournalEntryNotFoundError(exc.diag.message_primary) from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()
