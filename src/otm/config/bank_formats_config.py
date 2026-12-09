"""
Module: otm.config.bank_formats_config
Purpose: Loads, validates and seeds the ``bank-file-formats.json`` start-up file of an environment.

Each entry links a bank (``banks.json``), a kind of bank account (``bank-account-types.json``) and a file format code
(a parser in otm.importing.bank_file.FILE_FORMATS), meaning that bank's files of that format are imported for that kind
of account. Banks do not write a format alike, and one bank may write it differently for a cash account, a credit
card and a mortgage, so the link has all three. Like all default data it is initial data only: a link that is missing
is added, existing links are left alone, so editing the file never changes a deployed database. Links are changed in
the application (Setup > Bank file formats). See environments/README.md.
"""
import logging
from dataclasses import dataclass
from pathlib import Path

from otm.config.bank_config import BANK_ACCOUNT_TYPES
from otm.config.fields import choice_field, read_json_file, text_field
from otm.importing.bank_file import FILE_FORMATS

logger = logging.getLogger(__name__)

FILE_NAME = "bank-file-formats.json"


@dataclass(frozen=True)
class BankFileFormatConfig:
    """One link: files in this format from this bank are imported for this kind of bank account."""
    bank: str
    account_type: str
    file_format: str


def parse_bank_file_formats(data: object) -> list[BankFileFormatConfig]:
    """
    Validates the parsed JSON document and converts it to links.

    Args:
        data: The decoded ``bank-file-formats.json`` content.

    Returns:
        One BankFileFormatConfig per entry of ``bankFileFormats``, in file order.

    Raises:
        ValueError: If the structure or a value is invalid, or a link is repeated. The message names the entry.

    Example:
        >>> parse_bank_file_formats({"bankFileFormats": [{"bank": "anz", "accountType": "cash",
        ...     "fileFormat": "ofx"}]})[0].file_format
        'ofx'
    """
    entries = data.get("bankFileFormats") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ValueError("The file must contain a non-empty 'bankFileFormats' list.")
    links: list[BankFileFormatConfig] = []
    seen: set[tuple[str, str, str]] = set()
    for index, entry in enumerate(entries, start=1):
        context = f"bankFileFormats[{index}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{context} must be an object.")
        link = BankFileFormatConfig(
            text_field(entry, "bank", context, 50),
            choice_field(str(entry.get("accountType", "")), BANK_ACCOUNT_TYPES, "accountType", context),
            choice_field(str(entry.get("fileFormat", "")), tuple(FILE_FORMATS), "fileFormat", context))
        key = (link.bank.lower(), link.account_type, link.file_format)
        if key in seen:
            raise ValueError(f"{context}: duplicate link {link.bank}, {link.account_type}, {link.file_format}.")
        seen.add(key)
        links.append(link)
    return links


def load_bank_file_formats(path: Path) -> list[BankFileFormatConfig]:
    """
    Reads and validates a bank file format file.

    Args:
        path: Location of ``bank-file-formats.json``.

    Returns:
        The validated links.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the file is not valid JSON or fails validation. The message names the file.

    Example:
        >>> links = load_bank_file_formats(Path("accounts-setup/bank-file-formats.json"))
    """
    try:
        return parse_bank_file_formats(read_json_file(path))
    except ValueError as exc:
        raise ValueError(f"'{path}': {exc}") from exc


_INSERT_SQL = """
    insert into bank.bank_file_format (bank_id, bank_account_type_id, file_format)
    values (%(bank_id)s::smallint, %(type_id)s::smallint, %(file_format)s::varchar)
    on conflict do nothing
"""


def insert_missing_bank_file_formats(cursor: "psycopg2.extensions.cursor", links: list[BankFileFormatConfig]) -> int:
    """
    Adds the links that do not exist yet. The caller owns the transaction.

    Args:
        cursor: Open cursor inside the start-up data transaction (the banks and account types are added first).
        links: Validated links from load_bank_file_formats.

    Returns:
        The number of links added.

    Raises:
        ValueError: If a link names a bank or bank account type that does not exist.
        psycopg2.DatabaseError: If a statement fails.

    Example:
        >>> added = insert_missing_bank_file_formats(cursor, data.bank_file_formats)
    """
    cursor.execute("select bank, bank_id from bank.bank")
    bank_ids = dict(cursor.fetchall())
    cursor.execute("select bank_account_type, bank_account_type_id from bank.account_type")
    type_ids = dict(cursor.fetchall())
    added = 0
    for link in links:
        if link.bank not in bank_ids:
            raise ValueError(f"Bank file format '{link.file_format}': unknown bank '{link.bank}'. "
                             f"Known banks: {', '.join(sorted(bank_ids))}.")
        if link.account_type not in type_ids:
            raise ValueError(f"Bank file format '{link.file_format}' for bank '{link.bank}': unknown bank account type "
                             f"'{link.account_type}'. Known types: {', '.join(sorted(type_ids))}.")
        cursor.execute(_INSERT_SQL, {"bank_id": bank_ids[link.bank], "type_id": type_ids[link.account_type],
                                     "file_format": link.file_format})
        added += cursor.rowcount
    return added
