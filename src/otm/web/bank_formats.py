"""
Module: otm.web.bank_formats
Purpose: Lists, adds and removes the links between a bank, a kind of bank account and a file format.

A link (bank.bank_file_format) says that the bank's files in that format are imported for that kind of bank account.
Banks write formats differently, and one bank may use different layouts for a cash account, a credit card and a
mortgage, so the link has all three. Importing a file checks it (otm.importing.bank_file.check_format_allowed).
"""
from typing import Any

import psycopg2
import psycopg2.errors

from otm.importing.bank_file import FILE_FORMATS
from otm.web.lookups import LookupConflictError, LookupNotFoundError


def list_links(conn: "psycopg2.extensions.connection") -> dict:
    """
    Lists every link, and the banks, account types and formats a link can be made from.

    Args:
        conn: Open psycopg2 connection.

    Returns:
        Dict of links (bank_id, bank, bank_account_type_id, account_type, file_format, file_format_label,
        import_count of recorded imports that used the link), banks, account_types and file_formats (code and label).

    Raises:
        psycopg2.DatabaseError: If a query fails.

    Example:
        >>> list_links(conn)["links"][0]["file_format"]
        'ofx'
    """
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT f.bank_id, b.bank, f.bank_account_type_id, t.bank_account_type, f.file_format, "
            "(SELECT COUNT(*) FROM bank.import_file AS i INNER JOIN bank.account AS a "
            "  ON a.bank_account_id = i.bank_account_id WHERE a.bank_id = f.bank_id "
            "  AND a.bank_account_type_id = f.bank_account_type_id AND i.file_format = f.file_format) "
            "FROM bank.bank_file_format AS f "
            "INNER JOIN bank.bank AS b ON b.bank_id = f.bank_id "
            "INNER JOIN bank.account_type AS t ON t.bank_account_type_id = f.bank_account_type_id "
            "ORDER BY b.bank, t.bank_account_type_id, f.file_format")
        links = [{"bank_id": r[0], "bank": r[1], "bank_account_type_id": r[2], "account_type": r[3],
                  "file_format": r[4], "file_format_label": FILE_FORMATS.get(r[4], r[4]), "import_count": r[5]}
                 for r in cur.fetchall()]
        cur.execute("SELECT bank_id, bank, description FROM bank.bank ORDER BY bank")
        banks = [{"id": r[0], "name": r[1], "description": r[2]} for r in cur.fetchall()]
        cur.execute("SELECT bank_account_type_id, bank_account_type FROM bank.account_type "
                    "WHERE bank_account_type_id > 0 ORDER BY bank_account_type_id")
        account_types = [{"id": r[0], "name": r[1]} for r in cur.fetchall()]
        return {"links": links, "banks": banks, "account_types": account_types,
                "file_formats": [{"code": code, "label": label} for code, label in FILE_FORMATS.items()]}
    except psycopg2.DatabaseError:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def add_link(conn: "psycopg2.extensions.connection", data: Any) -> None:
    """
    Links a file format to a bank for one kind of bank account.

    Args:
        conn: Open psycopg2 connection.
        data: Request body: bank_id (int), bank_account_type_id (int) and file_format (a code of FILE_FORMATS).

    Returns:
        None

    Raises:
        ValueError: If the body is invalid or the format code is unknown.
        LookupNotFoundError: If the bank or account type does not exist.
        LookupConflictError: If the link already exists.
        psycopg2.DatabaseError: If the insert fails.

    Example:
        >>> add_link(conn, {"bank_id": 2, "bank_account_type_id": 1, "file_format": "ofx"})
    """
    if not isinstance(data, dict):
        raise ValueError("Request body must be a JSON object")
    ids = []
    for key in ("bank_id", "bank_account_type_id"):
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"'{key}' must be a whole number")
        ids.append(value)
    file_format = data.get("file_format")
    if file_format not in FILE_FORMATS:
        raise ValueError(f"'file_format' must be one of: {', '.join(FILE_FORMATS)}")
    cur = None
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO bank.bank_file_format (bank_id, bank_account_type_id, file_format) "
                    "VALUES (%s::smallint, %s::smallint, %s::varchar)", (ids[0], ids[1], file_format))
        conn.commit()
    except psycopg2.errors.UniqueViolation as exc:
        conn.rollback()
        raise LookupConflictError("That bank already has this format for this kind of account") from exc
    except psycopg2.errors.ForeignKeyViolation as exc:
        conn.rollback()
        raise LookupNotFoundError("Unknown bank or bank account type") from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def delete_link(conn: "psycopg2.extensions.connection", bank_id: int, bank_account_type_id: int,
                file_format: str) -> None:
    """
    Removes a link. Files already imported stay; later files of that format are refused for that bank and account type.

    Args:
        conn: Open psycopg2 connection.
        bank_id: The bank.
        bank_account_type_id: The kind of bank account.
        file_format: The format code.

    Returns:
        None

    Raises:
        LookupNotFoundError: If there is no such link.
        psycopg2.DatabaseError: If the delete fails.

    Example:
        >>> delete_link(conn, 2, 1, "ofx")
    """
    cur = None
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM bank.bank_file_format WHERE bank_id = %s::smallint "
                    "AND bank_account_type_id = %s::smallint AND file_format = %s::varchar",
                    (bank_id, bank_account_type_id, file_format))
        if cur.rowcount == 0:
            raise LookupNotFoundError("Bank file format link not found")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()
