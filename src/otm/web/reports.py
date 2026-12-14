"""
Module: otm.web.reports
Purpose: The list of reports in the Accounting > Reports and Banking menus, and the data every report reads.

A report is a page under /reports/<slug>. Add a report here and create its page, route and template; the
menu it names (Accounting > Reports or Banking) and the account ledger's back link pick it up. Reports read the ledger through the stored
functions books.get_account_balances (the balance at a date, or the movement between two dates) and
books.get_gl_date_range (the history a period selector can offer). This module checks the request
before the database is touched.
"""
import logging
import re
from dataclasses import dataclass
from datetime import date
from typing import Mapping, Optional

import psycopg2

logger = logging.getLogger(__name__)

PERIOD_PATTERN = re.compile(r'^\d{4}-(0[1-9]|1[0-2])$')
SPANS = ('month', 'ytd', 'year')
DEFAULT_TREND_MONTHS = 12
MAX_TREND_MONTHS = 120


@dataclass(frozen=True)
class Report:
    """
    One report page.

    Attributes:
        slug: Value of the ``from`` query parameter that a ledger page uses to link back, e.g. 'balance-sheet'.
        title: Menu and page title.
        endpoint: Flask endpoint name of the report page.
        menu: Menu the report is listed under: 'Reports' (Accounting > Reports) or 'Banking'.

    Example:
        >>> Report('balance-sheet', 'Balance sheet', 'balance_sheet_page').title
        'Balance sheet'
    """
    slug: str
    title: str
    endpoint: str
    menu: str = 'Reports'


REPORTS: tuple[Report, ...] = (
    Report('bank-accounts-summary', 'Bank accounts summary', 'bank_accounts_summary_page', menu='Banking'),
    Report('balance-sheet', 'Balance sheet', 'balance_sheet_page'),
    Report('net-worth', 'Net worth', 'net_worth_page'),
    Report('profit-and-loss', 'Profit and loss', 'profit_and_loss_page'),
    Report('net-worth-trend', 'Net worth - last 12 months', 'net_worth_trend_page'),
)


def find(slug: Optional[str]) -> Optional[Report]:
    """
    Looks a report up by its slug.

    Args:
        slug: The report's slug, or None.

    Returns:
        The report, or None when there is no such report.

    Raises:
        None

    Example:
        >>> find('balance-sheet').title
        'Balance sheet'
    """
    return next((report for report in REPORTS if report.slug == slug), None)


def valid_period(period: Optional[str]) -> Optional[str]:
    """
    Checks a year and month passed to a report page.

    Args:
        period: A 'YYYY-MM' string, or None.

    Returns:
        The period when it is a valid year and month, otherwise None.

    Raises:
        None

    Example:
        >>> valid_period('2026-06')
        '2026-06'
        >>> valid_period('2026-13') is None
        True
    """
    return period if period and PERIOD_PATTERN.match(period) else None


def valid_span(span: Optional[str]) -> Optional[str]:
    """
    Checks the span of time a report page was showing.

    Args:
        span: 'month', 'ytd' (January to the month) or 'year', or None.

    Returns:
        The span when it is one of those, otherwise None.

    Raises:
        None

    Example:
        >>> valid_span('ytd')
        'ytd'
        >>> valid_span('decade') is None
        True
    """
    return span if span in SPANS else None


def _date_arg(args: Mapping[str, str], key: str) -> Optional[date]:
    """
    Reads an optional ISO date query parameter.

    Args:
        args: The request's query parameters.
        key: Parameter name.

    Returns:
        The date, or None when the parameter is missing or empty.

    Raises:
        ValueError: If the value is not a YYYY-MM-DD date.

    Example:
        >>> _date_arg({'to': '2026-06-30'}, 'to')
        datetime.date(2026, 6, 30)
    """
    raw = args.get(key)
    if raw is None or raw.strip() == '':
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as exc:
        raise ValueError(f"'{key}' must be a date in YYYY-MM-DD format, got '{raw}'.") from exc


def parse_balance_period(args: Mapping[str, str]) -> tuple[Optional[date], date]:
    """
    Validates the period of a balances request.

    Args:
        args: The request's query parameters: to (YYYY-MM-DD, required) and from (YYYY-MM-DD, optional;
            leave it out for the balance at ``to``).

    Returns:
        (from date or None, to date).

    Raises:
        ValueError: If ``to`` is missing, a date is malformed, or ``from`` is after ``to``.

    Example:
        >>> parse_balance_period({'from': '2026-04-01', 'to': '2026-06-30'})
        (datetime.date(2026, 4, 1), datetime.date(2026, 6, 30))
    """
    d_to = _date_arg(args, 'to')
    if d_to is None:
        raise ValueError("'to' is required (YYYY-MM-DD).")
    d_from = _date_arg(args, 'from')
    if d_from is not None and d_from > d_to:
        raise ValueError(f"'from' ({d_from.isoformat()}) is after 'to' ({d_to.isoformat()}).")
    return d_from, d_to


def get_account_balances(conn: "psycopg2.extensions.connection", d_from: Optional[date], d_to: date) -> list[dict]:
    """
    Reads account balances through books.get_account_balances.

    Args:
        conn: Open psycopg2 connection.
        d_from: First ledger date to include, or None for the balance at d_to.
        d_to: Last ledger date to include.

    Returns:
        One dict per account: account_id, account_code, description, account_type, open_date (ISO),
        close_date (ISO) and balance (debits minus credits).

    Raises:
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> get_account_balances(conn, None, date(2026, 6, 30))[0]['account_code']
        '10001'
    """
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT account_id, account_code, description, account_type, open_date, close_date, balance "
            "FROM books.get_account_balances(%s::date, %s::date)",
            (d_from, d_to)
        )
        return [{
            'account_id': row[0],
            'account_code': row[1],
            'description': row[2],
            'account_type': row[3],
            'open_date': row[4].isoformat(),
            'close_date': row[5].isoformat(),
            # numeric arrives as Decimal; JSON needs a float
            'balance': float(row[6]),
        } for row in cur.fetchall()]
    finally:
        if cur:
            cur.close()


def parse_trend_request(args: Mapping[str, str]) -> tuple[date, int]:
    """
    Validates a net worth by month request.

    Args:
        args: The request's query parameters: to (YYYY-MM-DD, required; any date in the last month wanted) and
            months (optional whole number from 1 to MAX_TREND_MONTHS, default DEFAULT_TREND_MONTHS).

    Returns:
        (to date, number of months).

    Raises:
        ValueError: If ``to`` is missing or malformed, or months is not a whole number in range.

    Example:
        >>> parse_trend_request({'to': '2026-11-30', 'months': '6'})
        (datetime.date(2026, 11, 30), 6)
    """
    d_to = _date_arg(args, 'to')
    if d_to is None:
        raise ValueError("'to' is required (YYYY-MM-DD).")
    raw = args.get('months')
    if raw is None or raw.strip() == '':
        return d_to, DEFAULT_TREND_MONTHS
    try:
        months = int(raw)
    except ValueError as exc:
        raise ValueError(f"'months' must be a whole number, got '{raw}'.") from exc
    if not 1 <= months <= MAX_TREND_MONTHS:
        raise ValueError(f"'months' must be 1 to {MAX_TREND_MONTHS}, got {months}.")
    return d_to, months


def parse_exclude_revaluations(args: Mapping[str, str]) -> bool:
    """
    Reads the optional exclude_revaluations query parameter of the net worth trend request.

    Args:
        args: The request's query parameters; exclude_revaluations is true or false (default false).

    Returns:
        True to leave revaluations out.

    Raises:
        ValueError: If the value is not true or false.

    Example:
        >>> parse_exclude_revaluations({'exclude_revaluations': 'true'})
        True
    """
    value = args.get('exclude_revaluations', 'false').strip().lower()
    if value not in ('true', 'false'):
        raise ValueError('exclude_revaluations must be true or false')
    return value == 'true'


def get_net_worth_by_month(conn: "psycopg2.extensions.connection", d_to: date, months: int,
                           exclude_revaluations: bool = False) -> list[dict]:
    """
    Reads the net worth at the end of each of the last months through books.get_net_worth_by_month.

    Args:
        conn: Open psycopg2 connection.
        d_to: Any date in the last month wanted.
        months: How many months to return.
        exclude_revaluations: True to leave out revaluations (journal entries with a line on Revaluation Surplus).

    Returns:
        One dict per month, oldest first: month_end (ISO), assets, liabilities (a positive amount owed) and
        net_worth. Months before the first ledger entry are left out; the list is empty for an empty ledger.

    Raises:
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> get_net_worth_by_month(conn, date(2026, 11, 30), 12)[-1]['net_worth']
        7200.0
    """
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT month_end, assets, liabilities, net_worth FROM books.get_net_worth_by_month(%s::date, %s::int, %s::boolean)",
            (d_to, months, exclude_revaluations)
        )
        # numeric arrives as Decimal; JSON needs a float
        return [{'month_end': row[0].isoformat(), 'assets': float(row[1]), 'liabilities': float(row[2]),
                 'net_worth': float(row[3])} for row in cur.fetchall()]
    finally:
        if cur:
            cur.close()


def get_date_range(conn: "psycopg2.extensions.connection") -> dict:
    """
    Reads the first and last dates that have ledger entries through books.get_gl_date_range.

    Args:
        conn: Open psycopg2 connection.

    Returns:
        { first_date, last_date } as ISO dates, both None when the ledger is empty.

    Raises:
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> get_date_range(conn)
        {'first_date': '2024-01-03', 'last_date': '2026-11-30'}
    """
    cur = None
    try:
        cur = conn.cursor()
        cur.execute("SELECT first_date, last_date FROM books.get_gl_date_range()")
        first_date, last_date = cur.fetchone()
        return {
            'first_date': first_date.isoformat() if first_date else None,
            'last_date': last_date.isoformat() if last_date else None,
        }
    finally:
        if cur:
            cur.close()
