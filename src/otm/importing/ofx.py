"""
Module: otm.importing.ofx
Purpose: Imports one OFX (Open Financial Exchange) file into the PostgreSQL database.
Process:
    1. Parses the OFX file using ofxparse (with a regex pre-processor to fix common formatting errors).
    2. Inserts raw transactions into a staging table.
    3. Calls stored procedures to migrate staged data to the main transaction table and apply accounting rules.
"""
import datetime
import io
import logging
import re
import warnings
from pathlib import Path

import psycopg2
from bs4 import XMLParsedAsHTMLWarning
from ofxparse import OfxParser

from otm.config.environment import EnvironmentSettings
from otm.importing import duplicate_import_error

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

logger = logging.getLogger(__name__)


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


def import_ofx_file(settings: EnvironmentSettings, file_path: Path, bank_account_description: str,
                    overwrite: bool = False) -> None:
    """
    Imports an OFX file into the given bank account.

    Args:
        settings: Environment connection settings.
        file_path: The OFX file to import.
        bank_account_description: bank.account description identifying the target account.
        overwrite: Replace transactions already imported (same FITID) instead of failing.

    Raises:
        ValueError: If the file has transactions already imported and overwrite is False; nothing is imported.
        Exception: Any parse or database error; the transaction is rolled back.

    Example:
        >>> import_ofx_file(settings, Path("export.ofx"), "Tractor Bank Current Account")
    """
    account = parse_ofx(file_path.read_bytes())

    conn = psycopg2.connect(database=settings.database, user=settings.username, password=settings.password,
                            host=settings.host, port=settings.port)
    try:
        cur = conn.cursor()
        cur.execute("select * from books.get_bank_account_id (%s, %s)", (None, bank_account_description))
        n_bank_account_id = cur.fetchone()[0]
        cur.execute("select * from load.prepare_ofx (%s)", [n_bank_account_id])

        for transaction in account.statement.transactions:
            cur.execute(
                "select load.insert_ofx_transaction(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (n_bank_account_id,
                 datetime.datetime.now().date(),
                 0,
                 account.routing_number,
                 account.branch_id,
                 account.account_id,
                 account.account_type,
                 transaction.type,
                 transaction.date.date(),
                 transaction.amount,
                 transaction.id,
                 transaction.payee,
                 transaction.memo))

        cur.execute("select bank.insert_bank_transaction_from_ofx (%s::int4, %s::boolean)",
                    [n_bank_account_id, overwrite])
        n_import_identifier = cur.fetchone()[0]
        cur.execute("select bank.process_import_rules_from_bank_import (%s)", (n_import_identifier,))
        cur.execute("select books.insert_gl_from_bank_import (%s)", [n_import_identifier])
        conn.commit()
    except psycopg2.errors.UniqueViolation as exc:
        conn.rollback()
        raise duplicate_import_error(exc) from exc
    except Exception:
        conn.rollback()
        logger.exception("OFX import failed for %s", file_path.name)
        raise
    finally:
        conn.close()
