"""
Module: otm.importing.excel
Purpose: Imports one ANZ Excel transaction file (account or mortgage layout) into the PostgreSQL database.
Process:
    1. parse_anz_excel: reads the 'Transactions' sheet into rows of text matching the staging table.
    2. load_anz_excel: truncates the staging table via a stored procedure, bulk-inserts the rows, then calls stored
       procedures to process transactions, apply rules and update the General Ledger, all on the caller's connection.
"""
import io
from typing import BinaryIO, Union

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

from otm.importing import duplicate_import_error, post_import

# Staging columns filled from the file's own column headers; the rest of the table is filled by the loader
_FILE_COLUMNS = {
    False: ["Transaction Date", "Processed Date", "Type", "Details", "Particulars", "Code", "Reference", "Amount",
            "Balance", "To/From Account Number", "Conversion Charge", "Foreign Currency Amount"],
    True: ["Date", "Details", "Amount", "Balance"],
}


def _staging_table(mortgage: bool) -> str:
    """Returns the staging table name for a layout."""
    return "anz_mortgage_excel" if mortgage else "anz_excel"


def detect_anz_layout(data: bytes) -> bool:
    """
    Works out which ANZ layout a file has from the column headers of its 'Transactions' sheet.

    Args:
        data: The file's bytes.

    Returns:
        True for the mortgage layout (a ``Date`` column), False for the account layout (``Transaction Date``).

    Raises:
        ValueError: If the file has no 'Transactions' sheet or its headers match neither layout.
        Exception: Whatever pandas raises for a file it cannot read.

    Example:
        >>> detect_anz_layout(Path("statement.xlsx").read_bytes())
        False
    """
    try:
        columns = set(pd.read_excel(io.BytesIO(data), sheet_name="Transactions", nrows=0).columns)
    except ValueError as exc:
        raise ValueError(f"The file has no 'Transactions' sheet: {exc}") from exc
    if "Transaction Date" in columns:
        return False
    if "Date" in columns:
        return True
    raise ValueError("The 'Transactions' sheet has neither a 'Transaction Date' column (ANZ account) nor a "
                     "'Date' column (ANZ mortgage).")


def parse_anz_excel(source: Union[bytes, str, BinaryIO], mortgage: bool = False) -> list[tuple]:
    """
    Reads an ANZ Excel file into rows ready for the staging table.

    Args:
        source: The file's bytes, a path, or an open binary file object.
        mortgage: True for the ANZ mortgage layout, False for the standard ANZ account layout.

    Returns:
        One tuple of text (or None for an empty cell) per transaction, in the order of the layout's file columns.
        A column missing from the file is None.

    Raises:
        ValueError: If the file has no 'Transactions' sheet, or (account layout) has no Processed Date column or
            has lines with an empty processed date, which the bank has not processed yet.
        Exception: Whatever pandas raises for a file it cannot read.

    Example:
        >>> rows = parse_anz_excel(Path("statement.xlsx").read_bytes())
    """
    if isinstance(source, bytes):
        source = io.BytesIO(source)
    # pd.read_excel() rather than pd.ExcelFile(): ExcelFile kept the file open, causing errors downstream.
    try:
        frame = pd.read_excel(source, sheet_name="Transactions", converters={"Amount": str, "Balance": str})
    except ValueError as exc:
        raise ValueError(f"The file has no 'Transactions' sheet: {exc}") from exc

    # A line with an empty processed date is not final: the bank may still change it, so the whole file is refused
    # before the database is touched. A missing column, and blank (whitespace) cells, count as empty.
    if not mortgage:
        if "Processed Date" not in frame.columns:
            raise ValueError("The file has no 'Processed Date' column. Nothing was imported. Export the "
                             "transactions from the bank again.")
        unprocessed = [position + 2 for position, value in enumerate(frame["Processed Date"])
                       if pd.isna(value) or not str(value).strip()]
        if unprocessed:
            shown = ", ".join(str(row) for row in unprocessed[:5]) + (", ..." if len(unprocessed) > 5 else "")
            raise ValueError(
                f"The file has {len(unprocessed)} line(s) that the bank has not processed yet (no Processed Date; "
                f"sheet row {shown}). Nothing was imported. Export the transactions again once the bank has "
                "processed them, for example ending the day before.")

    columns = _FILE_COLUMNS[mortgage]
    frame = frame.reindex(columns=columns)
    # object dtype so empty cells become None rather than NaN
    frame = frame.astype(object).where(frame.notna(), None)
    return [tuple(None if value is None else str(value) for value in row)
            for row in frame.itertuples(index=False, name=None)]


def load_anz_excel(connection, rows: list[tuple], bank_account_description: str, mortgage: bool = False,
                   overwrite: bool = False) -> int:
    """
    Loads parsed ANZ Excel rows into the given bank account, in the connection's current transaction.

    The caller commits on success and rolls back on failure, so the truncated staging table is restored if
    anything fails.

    Args:
        connection: An open psycopg2 connection.
        rows: The rows returned by parse_anz_excel with the same mortgage value.
        bank_account_description: bank.account description identifying the target account.
        mortgage: True for the ANZ mortgage layout, False for the standard ANZ account layout.
        overwrite: Replace transactions already imported on the file's dates instead of failing.

    Returns:
        The import identifier.

    Raises:
        ValueError: If the file's dates are already imported and overwrite is False.
        psycopg2.Error: Any other database error.

    Example:
        >>> import_id = load_anz_excel(connection, rows, "Tractor Bank Current Account")
        >>> connection.commit()
    """
    table = _staging_table(mortgage)
    file_columns = ", ".join(f'"{name}"' for name in _FILE_COLUMNS[mortgage])
    cur = connection.cursor()
    try:
        if mortgage:
            cur.execute("select load.prepare_anz_mortgage_excel()")
        else:
            cur.execute("select load.prepare_anz_excel (%s, %s)", (None, bank_account_description))
        if rows:
            execute_values(
                cur,
                f"insert into load.{table} (bank_account_number, bank_account_friendly_name, {file_columns}) values %s",
                [(None, bank_account_description, *row) for row in rows])
        cur.execute(f"select bank.insert_bank_transaction_from_{table} (%s::varchar, %s::varchar, %s::boolean)",
                    (None, bank_account_description, overwrite))
        import_identifier = cur.fetchone()[0]
        post_import(cur, import_identifier)
        return import_identifier
    except psycopg2.errors.UniqueViolation as exc:
        raise duplicate_import_error(exc) from exc
    finally:
        cur.close()
