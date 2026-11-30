"""
Module: otm.config.bank_config
Purpose: Loads, validates and applies the private ``bank-accounts.json`` file of an environment.

The file lives in the environment's private folder (it holds account details that must not be
committed). It declares each bank account, the chart-of-accounts (general ledger) account it
posts to, and the folder where its bank files are dropped for import. Applying it creates or
updates ``bank.account``, ``books.account`` and ``bank.bank_account_gl_account_link`` rows;
nothing is ever deleted. See environments/README.md.
"""
import logging
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PureWindowsPath
from typing import Optional

import psycopg2

from otm.config.fields import choice_field, date_field, read_json_file, text_field

logger = logging.getLogger(__name__)

CONFIG_FILE_NAME = "bank-accounts.json"
DEFAULT_CLOSE_DATE = "2099-12-31"
BANK_ACCOUNT_TYPES = ("cash", "debt", "credit")
LEDGER_ACCOUNT_TYPES = ("asset", "liability")
FILE_FORMATS = ("ofx", "anz_excel", "anz_mortgage_excel")
# Ledger type used when the file does not name one: money held is an asset, money owed a liability
_DEFAULT_LEDGER_TYPE = {"cash": "asset", "debt": "liability", "credit": "liability"}
_ACCOUNT_CODE_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,10}$")
_MAX_DESCRIPTION_LENGTH = 50


@dataclass
class LedgerAccountConfig:
    """The chart-of-accounts account a bank account posts to."""
    account_code: str
    description: str
    account_type: str
    open_date: date
    close_date: date


@dataclass
class BankAccountConfig:
    """One bank account and its ledger account, as declared in ``bank-accounts.json``."""
    description: str
    account_type: str
    open_date: date
    close_date: date
    external_friendly_name: Optional[str]
    external_unique_identifier: Optional[str]
    ledger_account: LedgerAccountConfig
    incoming_folder: Optional[str] = None  # relative to the private folder
    file_format: Optional[str] = None


_text = text_field
_date = date_field
_choice = choice_field


def parse_bank_config(data: dict) -> list[BankAccountConfig]:
    """
    Validates the parsed JSON document and converts it to account configurations.

    Args:
        data: The decoded ``bank-accounts.json`` content.

    Returns:
        One BankAccountConfig per entry of ``bankAccounts``, in file order.

    Raises:
        ValueError: If the structure, a value or a uniqueness rule is invalid. The message names
            the offending entry.

    Example:
        >>> parse_bank_config({"bankAccounts": [{"description": "Everyday", "type": "cash",
        ...     "openDate": "2020-01-01", "ledgerAccount": {"accountCode": "10101"}}]})[0].description
        'Everyday'
    """
    entries = data.get("bankAccounts") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ValueError("The file must contain a non-empty 'bankAccounts' list.")

    accounts: list[BankAccountConfig] = []
    seen: dict[str, set[str]] = {"description": set(), "account code": set(), "ledger description": set(),
                                 "external identifier": set()}

    def check_unique(kind: str, value: Optional[str], context: str) -> None:
        if value is None:
            return
        if value.lower() in seen[kind]:
            raise ValueError(f"{context}: duplicate {kind} '{value}'.")
        seen[kind].add(value.lower())

    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"bankAccounts[{index}] must be an object.")
        context = f"bankAccounts[{index}]"
        description = _text(entry, "description", context, _MAX_DESCRIPTION_LENGTH)
        context = f"bank account '{description}'"
        account_type = _choice(str(entry.get("type", "")), BANK_ACCOUNT_TYPES, "type", context)
        open_date = _date(entry, "openDate", context)
        close_date = _date(entry, "closeDate", context, DEFAULT_CLOSE_DATE)
        if close_date < open_date:
            raise ValueError(f"{context}: 'closeDate' is before 'openDate'.")
        friendly_name = _text(entry, "externalFriendlyName", context, 256, required=False)
        external_id = _text(entry, "externalUniqueIdentifier", context, 56, required=False)

        ledger = entry.get("ledgerAccount")
        if not isinstance(ledger, dict):
            raise ValueError(f"{context}: 'ledgerAccount' is required.")
        ledger_context = f"{context} ledgerAccount"
        code = _text(ledger, "accountCode", ledger_context, 10)
        if not _ACCOUNT_CODE_PATTERN.match(code):
            raise ValueError(f"{ledger_context}: 'accountCode' must be 1-10 letters, digits, '.', '_' or '-'.")
        ledger_type = _choice(str(ledger.get("accountType", _DEFAULT_LEDGER_TYPE[account_type])),
                              LEDGER_ACCOUNT_TYPES, "accountType", ledger_context)
        ledger_account = LedgerAccountConfig(
            account_code=code,
            # The ledger account is named after the bank account unless the file says otherwise
            description=_text(ledger, "description", ledger_context, _MAX_DESCRIPTION_LENGTH, required=False) or description,
            account_type=ledger_type,
            open_date=_date(ledger, "openDate", ledger_context, open_date.isoformat()),
            close_date=_date(ledger, "closeDate", ledger_context, close_date.isoformat()),
        )

        incoming_folder = _text(entry, "incomingFolder", context, 260, required=False)
        if incoming_folder and (PureWindowsPath(incoming_folder).is_absolute() or ".." in PureWindowsPath(incoming_folder).parts
                                or incoming_folder.startswith(("/", "\\"))):
            raise ValueError(f"{context}: 'incomingFolder' must be a relative folder inside the private folder.")
        file_format = _text(entry, "format", context, 30, required=False)
        if file_format is not None:
            _choice(file_format, FILE_FORMATS, "format", context)

        check_unique("description", description, context)
        check_unique("account code", code, ledger_context)
        check_unique("ledger description", ledger_account.description, ledger_context)
        check_unique("external identifier", external_id, context)
        accounts.append(BankAccountConfig(description, account_type, open_date, close_date,
                                          friendly_name, external_id, ledger_account,
                                          incoming_folder, file_format))
    return accounts


def load_bank_config(path: Path) -> list[BankAccountConfig]:
    """
    Reads and validates a bank account configuration file.

    Args:
        path: Location of ``bank-accounts.json``.

    Returns:
        The validated account configurations.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the file is not valid JSON or fails validation. The message names the file.

    Example:
        >>> accounts = load_bank_config(Path("~/otm-private/my_env/bank-accounts.json").expanduser())
    """
    document = read_json_file(path)
    try:
        return parse_bank_config(document)
    except ValueError as exc:
        raise ValueError(f"'{path}': {exc}") from exc


_UPSERT_BANK_ACCOUNT_SQL = """
    insert into bank.account (bank_account_type_id, description, open_date, close_date,
                              external_friendly_name, external_unique_identifier)
    values ((select t.bank_account_type_id from bank.account_type as t where t.bank_account_type = %(type)s::varchar),
            %(description)s::varchar, %(open_date)s::date, %(close_date)s::date,
            %(friendly_name)s::varchar, %(external_id)s::varchar)
    on conflict (description) do update
    set bank_account_type_id = excluded.bank_account_type_id,
        open_date = excluded.open_date,
        close_date = excluded.close_date,
        external_friendly_name = excluded.external_friendly_name,
        external_unique_identifier = excluded.external_unique_identifier
    returning bank_account_id
"""

_UPSERT_LEDGER_ACCOUNT_SQL = """
    insert into books.account (account_type_id, account_code, description, open_date, close_date, bank_account_id)
    values ((select t.account_type_id from books.account_type as t where t.account_type = %(type)s::varchar),
            %(code)s::char(10), %(description)s::varchar, %(open_date)s::date, %(close_date)s::date,
            %(bank_account_id)s::int)
    on conflict (account_code) do update
    set account_type_id = excluded.account_type_id,
        description = excluded.description,
        open_date = excluded.open_date,
        close_date = excluded.close_date,
        bank_account_id = excluded.bank_account_id
    returning account_id
"""

_INSERT_LINK_SQL = """
    insert into bank.bank_account_gl_account_link (bank_account_id, account_id, is_default)
    select %(bank_account_id)s::int, %(account_id)s::int, true
    where not exists (
        select 1
        from bank.bank_account_gl_account_link as l
        where l.bank_account_id = %(bank_account_id)s::int
            and l.account_id = %(account_id)s::int
    )
"""


def apply_bank_config(connection: "psycopg2.extensions.connection", accounts: list[BankAccountConfig]) -> None:
    """
    Creates or updates the bank accounts, ledger accounts and links in one transaction.

    Bank accounts are matched on ``description`` and ledger accounts on ``account_code``. Existing
    rows are updated to match the file; rows absent from the file are left alone, so running it
    repeatedly is safe. Any failure rolls everything back.

    Args:
        connection: Open psycopg2 connection to the environment's database.
        accounts: Validated configurations from load_bank_config.

    Returns:
        None

    Raises:
        psycopg2.DatabaseError: If a statement fails, for example when a ledger description is
            already used by a different account code.

    Example:
        >>> apply_bank_config(connection, load_bank_config(Path("bank-accounts.json")))
    """
    cursor = None
    try:
        cursor = connection.cursor()
        for account in accounts:
            cursor.execute(_UPSERT_BANK_ACCOUNT_SQL, {
                "type": account.account_type,
                "description": account.description,
                "open_date": account.open_date,
                "close_date": account.close_date,
                "friendly_name": account.external_friendly_name,
                "external_id": account.external_unique_identifier,
            })
            bank_account_id = cursor.fetchone()[0]

            ledger = account.ledger_account
            cursor.execute(_UPSERT_LEDGER_ACCOUNT_SQL, {
                "type": ledger.account_type,
                "code": ledger.account_code,
                "description": ledger.description,
                "open_date": ledger.open_date,
                "close_date": ledger.close_date,
                "bank_account_id": bank_account_id,
            })
            account_id = cursor.fetchone()[0]

            cursor.execute(_INSERT_LINK_SQL, {"bank_account_id": bank_account_id, "account_id": account_id})
            logger.info("  %s -> ledger %s (%s)", account.description, ledger.account_code, ledger.description)
        connection.commit()
    except psycopg2.DatabaseError as exc:
        connection.rollback()
        logger.error("Database error applying bank account configuration: %s", exc)
        raise
    except Exception:
        connection.rollback()
        logger.error("Unexpected error applying bank account configuration", exc_info=True)
        raise
    finally:
        if cursor:
            cursor.close()
