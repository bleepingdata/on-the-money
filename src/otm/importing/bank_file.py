"""
Module: otm.importing.bank_file
Purpose: Imports one bank file, given as bytes, into one existing bank account. The command line and the web app
    both call it, so a file imports the same way from either.

The format is worked out from the file: OFX/QFX by extension, ANZ Excel by extension and then by the column
headers of its 'Transactions' sheet (account or mortgage layout). Nothing is read from or written to disk here.
"""
import hashlib
import logging
import os
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

import psycopg2
import psycopg2.errors

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = (".ofx", ".qfx", ".xls", ".xlsx")
_OFX_EXTENSIONS = (".ofx", ".qfx")
# The parsers there are, by the code stored in bank.import_file and bank.bank_file_format. Which of them a bank
# uses for which kind of account is data (bank.bank_file_format), because banks do not all write a format alike.
FILE_FORMATS = {
    "ofx": "OFX / QFX",
    "anz_excel": "ANZ Excel (account)",
    "anz_mortgage_excel": "ANZ Excel (mortgage)",
}


class BankAccountNotFoundError(LookupError):
    """No bank account has the given id or description."""


class ImportRecordNotFoundError(LookupError):
    """No recorded import has the given id."""


@dataclass
class ImportResult:
    """
    What one imported (or previewed) file added.

    ``file_account_id`` is the account id the OFX file itself carries (None for Excel) and ``account_external_id`` is
    the bank account's own external identifier, so the two can be compared by eye; a bank may mask the file's, so
    they are never compared by the code. ``first_lines`` are the oldest transactions of the file and ``last_lines``
    the newest (empty when the file is short enough for ``first_lines`` to hold them all). ``same_file_imports`` are
    earlier, not voided imports of a file with the same SHA-256.
    """
    file_name: str
    file_format: str
    import_identifier: int
    transaction_count: int
    first_date: Optional[date]
    last_date: Optional[date]
    import_file_id: Optional[int] = None
    is_preview: bool = False
    file_account_id: Optional[str] = None
    account_external_id: Optional[str] = None
    first_lines: list = field(default_factory=list)
    last_lines: list = field(default_factory=list)
    same_file_imports: list = field(default_factory=list)


def detect_format(file_name: str, data: bytes) -> str:
    """
    Works out a file's format from its name and, for Excel, its content.

    Args:
        file_name: The file's name; only the extension is used.
        data: The file's bytes.

    Returns:
        ``ofx``, ``anz_excel`` or ``anz_mortgage_excel``.

    Raises:
        ValueError: If the extension is not supported, or an Excel file matches neither ANZ layout.

    Example:
        >>> detect_format("statement.ofx", b"")
        'ofx'
    """
    extension = os.path.splitext(file_name)[1].lower()
    if extension in _OFX_EXTENSIONS:
        return "ofx"
    if extension in (".xls", ".xlsx"):
        # Loaded on demand so only the libraries for the formats in use are needed
        from otm.importing.excel import detect_anz_layout
        try:
            return "anz_mortgage_excel" if detect_anz_layout(data) else "anz_excel"
        except Exception as exc:
            raise ValueError(f"'{file_name}' is not a readable ANZ Excel file: {exc}") from exc
    # TODO: support Kiwibank JSON exports (sample: sample-bank-files\kiwibank-mortgage\kiwibank-mortgage-2025-11.json.sample
    # in the test-data set). Add a parser and a file format code, then link it to Kiwibank in bank.bank_file_format.
    if extension == ".json":
        raise ValueError(f"'{file_name}' is a JSON file. JSON bank files (for example Kiwibank's) are not supported yet; "
                         f"use the bank's OFX export. Supported: {', '.join(SUPPORTED_EXTENSIONS)}.")
    raise ValueError(f"'{file_name}' is not a supported file type. Supported: {', '.join(SUPPORTED_EXTENSIONS)}.")


def check_format_allowed(connection: "psycopg2.extensions.connection", bank_account_id: int, file_name: str,
                         file_format: str) -> None:
    """
    Checks that the account's bank can import this format for this kind of account.

    Banks do not write a format alike, and one bank may write it differently for a cash account, a credit card and a
    mortgage, so what may be imported is the bank and account type of the account (bank.bank_file_format).

    Args:
        connection: Open psycopg2 connection (its transaction is left as it was).
        bank_account_id: The bank account the file is for; it must exist.
        file_name: The file's name, for the message.
        file_format: The detected format code.

    Returns:
        None

    Raises:
        ValueError: If the bank is not set up for the format and account type. The message lists what is.
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> check_format_allowed(connection, 3, "statement.ofx", "ofx")
    """
    cursor = connection.cursor()
    try:
        cursor.execute(
            "select b.description, t.bank_account_type, "
            "coalesce(array_agg(f.file_format order by f.file_format) filter (where f.file_format is not null), '{}') "
            "from bank.account as a "
            "inner join bank.bank as b on b.bank_id = a.bank_id "
            "inner join bank.account_type as t on t.bank_account_type_id = a.bank_account_type_id "
            "left join bank.bank_file_format as f on f.bank_id = a.bank_id "
            "and f.bank_account_type_id = a.bank_account_type_id "
            "where a.bank_account_id = %s::int4 group by b.description, t.bank_account_type", (bank_account_id,))
        row = cursor.fetchone()
    finally:
        cursor.close()
    if row is None or file_format in row[2]:
        return
    bank, account_type, formats = row
    supported = ", ".join(FILE_FORMATS.get(code, code) for code in formats) or "none"
    raise ValueError(f"'{file_name}' is a {FILE_FORMATS[file_format]} file, which is not set up for {bank} "
                     f"{account_type} accounts. Supported: {supported}. Formats are linked to banks under "
                     "Setup > Bank file formats.")


def find_bank_account(connection: "psycopg2.extensions.connection", description: str) -> tuple[int, str]:
    """
    Finds a bank account by its description, ignoring case.

    Args:
        connection: Open psycopg2 connection.
        description: The bank account's description.

    Returns:
        (bank_account_id, description as stored).

    Raises:
        BankAccountNotFoundError: If there is no such account. The message lists the accounts that exist.
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> find_bank_account(connection, "anz credit card")
        (3, 'ANZ Credit Card')
    """
    cursor = connection.cursor()
    try:
        cursor.execute("select bank_account_id, description from bank.account order by description")
        accounts = cursor.fetchall()
    finally:
        cursor.close()
        connection.rollback()  # a read: end the transaction
    for bank_account_id, stored in accounts:
        if stored.lower() == description.strip().lower():
            return bank_account_id, stored
    known = ", ".join(stored for _, stored in accounts) or "(none)"
    raise BankAccountNotFoundError(f"There is no bank account '{description}'. Bank accounts: {known}")


_LINES_SHOWN = 3


def _sample_lines(cursor, import_identifier: int, bank_account_id: int, count: int) -> tuple[list, list]:
    """Reads the oldest and the newest few transactions of an import, for the person to eyeball."""
    def read(direction: str, limit: int) -> list[dict]:
        cursor.execute(
            "select transaction_date, amount::numeric, coalesce(nullif(ofx_name, ''), nullif(details, ''), '') "
            "from bank.transaction where import_identifier = %s::int8 and bank_account_id = %s::int4 "
            f"order by file_sequence {direction}, transaction_id {direction} limit %s::int4",
            (import_identifier, bank_account_id, limit))
        return [{"date": row[0].isoformat(), "amount": str(row[1]), "description": row[2]} for row in cursor.fetchall()]

    if count <= 2 * _LINES_SHOWN:
        return read("asc", count), []
    return read("asc", _LINES_SHOWN), list(reversed(read("desc", _LINES_SHOWN)))


def find_same_file(connection: "psycopg2.extensions.connection", file_sha256: str) -> list[dict]:
    """
    Finds earlier imports of a file with the same content, ignoring voided ones.

    Args:
        connection: Open psycopg2 connection (its transaction is left as it was).
        file_sha256: The SHA-256 of the file's bytes, in hex.

    Returns:
        One dict per earlier import, newest first: import_file_id, bank_account, file_name and imported_at (ISO).

    Raises:
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> find_same_file(connection, hashlib.sha256(data).hexdigest())[0]["bank_account"]
        'ANZ Credit Card'
    """
    cursor = connection.cursor()
    try:
        cursor.execute(
            "select f.import_file_id, a.description, f.file_name, f.imported_at from bank.import_file as f "
            "inner join bank.account as a on a.bank_account_id = f.bank_account_id "
            "where f.file_sha256 = %s::char(64) and f.voided_at is null "
            "order by f.imported_at desc, f.import_file_id desc", (file_sha256,))
        return [{"import_file_id": row[0], "bank_account": row[1], "file_name": row[2],
                 "imported_at": row[3].isoformat(timespec="seconds")} for row in cursor.fetchall()]
    finally:
        cursor.close()


def import_bank_file(connection: "psycopg2.extensions.connection", file_name: str, data: bytes,
                     bank_account_id: int, overwrite: bool = False, commit: bool = True) -> ImportResult:
    """
    Imports one file into an existing bank account in a single transaction.

    The file is parsed before the database is touched, and the load is committed only if every step (staging,
    transactions, rules, ledger, monthly summary, and the permanent record of the file in bank.import_file)
    succeeds; otherwise nothing is changed.

    With ``commit=False`` everything is done but left uncommitted, so the caller can look at the result and then roll
    back (a preview). A file that fails is undone back to where it started, so earlier files of the same
    uncommitted batch stay.

    Args:
        connection: Open psycopg2 connection; with commit=True this function commits or rolls back on it.
        file_name: The file's name, used to tell its type and in messages.
        data: The file's bytes.
        bank_account_id: The bank account to import into.
        overwrite: Replace transactions the file duplicates instead of refusing the file.
        commit: False to leave the transaction open for the caller (a preview).

    Returns:
        What was imported (``is_preview`` is True when commit is False).

    Raises:
        BankAccountNotFoundError: If the bank account does not exist.
        ValueError: If the file is not a supported or readable bank file, or it duplicates transactions and
            overwrite is False.
        psycopg2.DatabaseError: Any other database error.

    Example:
        >>> import_bank_file(connection, "statement.ofx", Path("statement.ofx").read_bytes(), 3).transaction_count
        12
    """
    file_format = detect_format(file_name, data)
    file_sha256 = hashlib.sha256(data).hexdigest()

    cursor = connection.cursor()
    try:
        cursor.execute("select description, external_unique_identifier from bank.account "
                       "where bank_account_id = %s::int4", (bank_account_id,))
        row = cursor.fetchone()
    finally:
        cursor.close()
    if row is None:
        if commit:
            connection.rollback()
        raise BankAccountNotFoundError(f"Bank account {bank_account_id} not found")
    description, account_external_id = row
    try:
        check_format_allowed(connection, bank_account_id, file_name, file_format)
    except ValueError:
        if commit:
            connection.rollback()
        raise
    same_file_imports = find_same_file(connection, file_sha256)

    cursor = connection.cursor()
    cursor.execute("savepoint bank_file_import")
    cursor.close()
    try:
        file_account_id = None
        if file_format == "ofx":
            from otm.importing.ofx import load_ofx, parse_ofx
            try:
                parsed = parse_ofx(data)
            except Exception as exc:
                raise ValueError(f"'{file_name}' could not be read as an OFX file: {exc}") from exc
            file_account_id = getattr(parsed, "account_id", None)
            import_identifier = load_ofx(connection, parsed, description, overwrite=overwrite)
        else:
            from otm.importing.excel import load_anz_excel, parse_anz_excel
            mortgage = file_format == "anz_mortgage_excel"
            try:
                rows = parse_anz_excel(data, mortgage=mortgage)
            except ValueError:
                raise
            except Exception as exc:
                raise ValueError(f"'{file_name}' could not be read as an Excel file: {exc}") from exc
            import_identifier = load_anz_excel(connection, rows, description, mortgage=mortgage, overwrite=overwrite)

        cursor = connection.cursor()
        try:
            cursor.execute("select count(*), min(transaction_date), max(transaction_date) "
                           "from bank.transaction where import_identifier = %s::int8", (import_identifier,))
            count, first_date, last_date = cursor.fetchone()
            first_lines, last_lines = _sample_lines(cursor, import_identifier, bank_account_id, count)
            # The permanent record of the import, in the same transaction: a failed import leaves none
            cursor.execute(
                "insert into bank.import_file (import_identifier, bank_account_id, file_name, file_format, file_size, "
                "file_sha256, file_content, transaction_count, first_transaction_date, last_transaction_date, "
                "was_overwrite) values (%s::int8, %s::int4, %s::varchar, %s::varchar, %s::int4, %s::char(64), "
                "%s::bytea, %s::int4, %s::date, %s::date, %s::boolean) returning import_file_id",
                (import_identifier, bank_account_id, file_name[:260], file_format, len(data),
                 file_sha256, psycopg2.Binary(data), count, first_date, last_date, overwrite))
            import_file_id = cursor.fetchone()[0]
            cursor.execute("release savepoint bank_file_import")
        finally:
            cursor.close()
        if commit:
            connection.commit()
    except Exception:
        if commit:
            connection.rollback()
        else:
            cursor = connection.cursor()
            cursor.execute("rollback to savepoint bank_file_import")
            cursor.close()
        raise
    logger.info("%s %s into '%s': %d transaction(s)", "Previewed" if not commit else "Imported", file_name, description, count)
    return ImportResult(file_name, file_format, import_identifier, count, first_date, last_date,
                        import_file_id if commit else None, not commit,
                        None if file_account_id is None else str(file_account_id), account_external_id,
                        first_lines, last_lines, same_file_imports)


def void_import(connection: "psycopg2.extensions.connection", import_file_id: int, reason: str,
                dry_run: bool = False) -> dict:
    """
    Voids an import made by mistake: deletes its bank transactions and their ledger entries (and any links and
    splits on them) and marks its record voided with the reason. The record and the file stay.

    Args:
        connection: Open psycopg2 connection; this function commits (or rolls back for a dry run).
        import_file_id: bank.import_file id, from list_imports.
        reason: Why it is voided; required.
        dry_run: True to report what would be deleted and change nothing.

    Returns:
        { transactions, gl_rows, splits, manual_links, transfer_links, was_dry_run }: how many of each were
        (or, for a dry run, would be) deleted.

    Raises:
        ImportRecordNotFoundError: If there is no such import.
        ValueError: If the reason is missing or the import is already voided.
        psycopg2.DatabaseError: Any other database error.

    Example:
        >>> void_import(connection, 12, "Imported into the wrong account")["transactions"]
        8
    """
    cursor = connection.cursor()
    try:
        cursor.execute("select * from bank.void_bank_import(%s::int4, %s::varchar)", (import_file_id, reason))
        row = cursor.fetchone()
        if dry_run:
            connection.rollback()
        else:
            connection.commit()
    except psycopg2.errors.NoDataFound as exc:
        connection.rollback()
        raise ImportRecordNotFoundError(exc.diag.message_primary) from exc
    except psycopg2.errors.InvalidParameterValue as exc:
        connection.rollback()
        raise ValueError(" ".join(part for part in (exc.diag.message_primary, exc.diag.message_hint) if part)) from exc
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
    return {"transactions": row[0], "gl_rows": row[1], "splits": row[2], "manual_links": row[3],
            "transfer_links": row[4], "was_dry_run": dry_run}


def list_imports(connection: "psycopg2.extensions.connection", bank_account_id: Optional[int] = None,
                 limit: int = 50) -> list[dict]:
    """
    Lists the recorded imports, newest first. The file content is not included.

    Args:
        connection: Open psycopg2 connection.
        bank_account_id: Only this bank account's imports, or None for every account.
        limit: Most imports to return.

    Returns:
        One dict per import: import_file_id, bank_account_id, bank_account, file_name, file_format, file_size,
        file_sha256, transaction_count, first_date, last_date (ISO dates or None), was_overwrite, imported_at (ISO),
        voided_at (ISO or None) and void_reason (None unless voided).

    Raises:
        BankAccountNotFoundError: If a bank account is given and does not exist.
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> list_imports(connection, 3, 10)[0]["file_name"]
        'statement-2026-01.ofx'
    """
    cursor = connection.cursor()
    try:
        if bank_account_id is not None:
            cursor.execute("select 1 from bank.account where bank_account_id = %s::int4", (bank_account_id,))
            if cursor.fetchone() is None:
                raise BankAccountNotFoundError(f"Bank account {bank_account_id} not found")
        cursor.execute(
            "select f.import_file_id, f.bank_account_id, a.description, f.file_name, f.file_format, f.file_size, "
            "f.file_sha256, f.transaction_count, f.first_transaction_date, f.last_transaction_date, "
            "f.was_overwrite, f.imported_at, f.voided_at, f.void_reason "
            "from bank.import_file as f inner join bank.account as a on a.bank_account_id = f.bank_account_id "
            "where f.bank_account_id = coalesce(%s::int4, f.bank_account_id) "
            "order by f.imported_at desc, f.import_file_id desc limit %s::int4", (bank_account_id, limit))
        rows = cursor.fetchall()
    finally:
        cursor.close()
        connection.rollback()  # a read: end the transaction
    return [{"import_file_id": row[0], "bank_account_id": row[1], "bank_account": row[2], "file_name": row[3],
             "file_format": row[4], "file_size": row[5], "file_sha256": row[6].strip(), "transaction_count": row[7],
             "first_date": row[8].isoformat() if row[8] else None,
             "last_date": row[9].isoformat() if row[9] else None, "was_overwrite": row[10],
             "imported_at": row[11].isoformat(timespec="seconds"),
             "voided_at": row[12].isoformat(timespec="seconds") if row[12] else None,
             "void_reason": row[13]} for row in rows]


def get_import_file(connection: "psycopg2.extensions.connection", import_file_id: int) -> tuple[str, bytes]:
    """
    Reads back the file that an import recorded.

    Args:
        connection: Open psycopg2 connection.
        import_file_id: Primary key from list_imports.

    Returns:
        (file name, the file's original bytes).

    Raises:
        ImportRecordNotFoundError: If there is no such record.
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> name, data = get_import_file(connection, 12)
    """
    cursor = connection.cursor()
    try:
        cursor.execute("select file_name, file_content from bank.import_file where import_file_id = %s::int4",
                       (import_file_id,))
        row = cursor.fetchone()
    finally:
        cursor.close()
        connection.rollback()  # a read: end the transaction
    if row is None:
        raise ImportRecordNotFoundError(f"Import record {import_file_id} not found")
    return row[0], bytes(row[1])
