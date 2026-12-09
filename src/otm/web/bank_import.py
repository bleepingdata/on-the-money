"""
Module: otm.web.bank_import
Purpose: Imports (or previews) the bank files uploaded in the browser into one existing bank account, for the web app.

The files are read from the request and never stored on disk. Each file is imported in its own transaction by
the same code as ``python -m otm import``, on a connection of its own, so an import never shares the web app's
long-lived connection with other requests.
"""
import logging
from typing import Callable

import psycopg2

from otm.importing.bank_file import BankAccountNotFoundError, import_bank_file

logger = logging.getLogger(__name__)

IMPORTED = "imported"
PREVIEWED = "previewed"
FAILED = "failed"
SKIPPED = "skipped"


def import_files(connect: Callable[[], "psycopg2.extensions.connection"], bank_account_id: int,
                 files: list[tuple[str, bytes]], overwrite: bool, preview: bool = False) -> list[dict]:
    """
    Imports uploaded files into a bank account, in file name order, stopping at the first file that fails.

    Files go in name order (so statements named by month arrive oldest first, whichever order the browser sent
    them). Later files may depend on earlier ones, so once a file fails the rest are not attempted and are
    reported as skipped; files already imported stay imported.

    With ``preview`` the files go through the real import in one transaction that is rolled back at the end, so
    nothing is kept but the results show what would happen (a duplicate refusal, the effect of earlier files).

    Args:
        connect: Opens a new database connection; it is closed before this returns.
        bank_account_id: The bank account to import into.
        files: (file name, content) for each uploaded file.
        overwrite: Replace transactions a file duplicates instead of refusing that file.
        preview: True to change nothing.

    Returns:
        One dict per file, in the order imported: file_name, status (imported, previewed, failed or skipped), message and, when
        imported (or previewed), file_format, transaction_count, first_date and last_date (ISO dates), file_account_id
        (the account id an OFX file carries), account_external_id (the bank account's own), first_lines and last_lines
        (the oldest and newest transactions), same_file_imports (earlier imports of the same file) and, when really
        imported, import_file_id.

    Raises:
        BankAccountNotFoundError: If the bank account does not exist.
        psycopg2.DatabaseError: If the database cannot be reached.

    Example:
        >>> import_files(connect, 3, [("2026-01.ofx", data)], False)[0]["status"]
        'imported'
    """
    results: list[dict] = []
    connection = connect()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute("select 1 from bank.account where bank_account_id = %s::int4", (bank_account_id,))
            exists = cursor.fetchone() is not None
        finally:
            cursor.close()
            connection.rollback()  # a read: end the transaction
        if not exists:
            raise BankAccountNotFoundError(f"Bank account {bank_account_id} not found")

        has_failed = False
        for file_name, data in sorted(files, key=lambda item: item[0].lower()):
            if has_failed:
                results.append({"file_name": file_name, "status": SKIPPED,
                                "message": "Not imported because an earlier file failed."})
                continue
            try:
                # A preview goes through the real import without committing, so it shows exactly what would happen,
                # including a duplicate refusal and the effect of the files before it
                result = import_bank_file(connection, file_name, data, bank_account_id, overwrite=overwrite,
                                          commit=not preview)
            except ValueError as exc:
                logger.warning("%s of %s refused: %s", "Preview" if preview else "Import", file_name, exc)
                has_failed = True
                results.append({"file_name": file_name, "status": FAILED, "message": str(exc)})
            except psycopg2.Error as exc:
                logger.error("Database error importing %s: %s", file_name, exc, exc_info=True)
                has_failed = True
                connection.rollback()
                results.append({"file_name": file_name, "status": FAILED,
                                "message": f"Database error: {str(exc).strip()}"})
            else:
                results.append({
                    "file_name": file_name, "status": PREVIEWED if preview else IMPORTED,
                    "file_format": result.file_format, "transaction_count": result.transaction_count,
                    "first_date": result.first_date.isoformat() if result.first_date else None,
                    "last_date": result.last_date.isoformat() if result.last_date else None,
                    "import_file_id": result.import_file_id, "file_account_id": result.file_account_id,
                    "account_external_id": result.account_external_id, "first_lines": result.first_lines,
                    "last_lines": result.last_lines, "same_file_imports": result.same_file_imports,
                    "message": (f"Would import {result.transaction_count} transaction(s)." if preview
                                else f"Imported {result.transaction_count} transaction(s)."),
                })
        if preview:
            connection.rollback()  # nothing of a preview is kept
    finally:
        connection.close()
    return results
