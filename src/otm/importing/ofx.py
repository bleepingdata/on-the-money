"""
Module: otm.importing.ofx
Purpose: Imports one OFX (Open Financial Exchange) file into the PostgreSQL database.
Process:
    1. parse_ofx: parses the file bytes using ofxparse (with a regex pre-processor to fix common formatting errors).
    2. load_ofx: inserts raw transactions into a staging table, calls stored procedures to migrate them to the
       main transaction table, apply the import rules and post the ledger, all on the caller's connection.
"""
import datetime
import io
import re
import warnings

import psycopg2
from bs4 import XMLParsedAsHTMLWarning
from ofxparse import OfxParser

from otm.importing import duplicate_import_error, post_import

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)


def parse_ofx(data: bytes):
    """
    Parses OFX file contents and returns the account with its statement.

    ofxparse reads the body as ASCII unless an SGML-style ``ENCODING`` header says otherwise, which XML
    (OFX 2) files do not have, so any non-ASCII character (a masked account number such as ``•••• 4321``, an
    accented merchant name) would fail the whole file. The text is decoded as UTF-8 and the non-ASCII
    characters are passed to the parser as numeric character references, which it turns back into the
    original characters.

    Args:
        data: The raw bytes of the .ofx or .qfx file.

    Returns:
        The ofxparse account (``statement.transactions``, ``account_id`` and so on).

    Raises:
        Exception: Whatever ofxparse raises for a file it cannot parse.

    Example:
        >>> parse_ofx(Path("export.ofx").read_bytes()).account_id
        '•••• 4321'
    """
    ofx_str = data.decode("utf-8", errors="ignore")
    # An empty <NAME> tag crashes ofxparse, so give it a placeholder value
    ofx_str = re.sub(r"<NAME>\s*(?=<)", r"<NAME>UNKNOWN", ofx_str)
    return OfxParser.parse(io.BytesIO(ofx_str.encode("ascii", errors="xmlcharrefreplace"))).account


def load_ofx(connection, account, bank_account_description: str, overwrite: bool = False) -> int:
    """
    Loads a parsed OFX statement into the given bank account, in the connection's current transaction.

    The caller commits on success and rolls back on failure, so the staging, the transactions, the rules
    and the ledger entries all succeed or fail together.

    Args:
        connection: An open psycopg2 connection.
        account: The ofxparse account returned by parse_ofx.
        bank_account_description: bank.account description identifying the target account.
        overwrite: Replace transactions already imported (same FITID) instead of failing.

    Returns:
        The import identifier.

    Raises:
        ValueError: If the file has transactions already imported and overwrite is False.
        psycopg2.Error: Any other database error.

    Example:
        >>> import_id = load_ofx(connection, parse_ofx(data), "Tractor Bank Current Account")
        >>> connection.commit()
    """
    cur = connection.cursor()
    try:
        cur.execute("select * from books.get_bank_account_id (%s, %s)", (None, bank_account_description))
        n_bank_account_id = cur.fetchone()[0]
        cur.execute("select * from load.prepare_ofx (%s)", [n_bank_account_id])

        today = datetime.date.today()
        for transaction in account.statement.transactions:
            cur.execute(
                "select load.insert_ofx_transaction(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (n_bank_account_id, today, 0, account.routing_number, account.branch_id, account.account_id,
                 account.account_type, transaction.type, transaction.date.date(), transaction.amount,
                 transaction.id, transaction.payee, transaction.memo))

        cur.execute("select bank.insert_bank_transaction_from_ofx (%s::int4, %s::boolean)",
                    [n_bank_account_id, overwrite])
        import_identifier = cur.fetchone()[0]
        post_import(cur, import_identifier)
        return import_identifier
    except psycopg2.errors.UniqueViolation as exc:
        raise duplicate_import_error(exc) from exc
    finally:
        cur.close()
