"""
Module: otm.config.bank_config
Purpose: Loads, validates and seeds the ``bank-accounts.json`` start-up file of an environment.

The file lives in the environment's private ``accounts-setup`` folder (it holds account details
that must not be committed). It declares each bank account, the chart-of-accounts (general
ledger) account it posts to, its opening balance, and the folder where its bank files are dropped
for import. Like all default data it is initial data only: a bank account that is missing from
the database is created together with its ledger account, link and opening balance; one that
already exists is left untouched, so editing the file never changes a deployed database. See
environments/README.md.
"""
import logging
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path, PureWindowsPath
from typing import Optional

import psycopg2

from otm.config.fields import amount_field, choice_field, date_field, read_json_file, text_field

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
OPENING_BALANCE_MEMO = "Opening balance"
OPENING_BALANCE_EQUITY_DESCRIPTION = "Opening Balance Equity"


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
    # As the bank shows it: money held for cash accounts, money owed for debt and credit accounts
    opening_balance: Decimal = Decimal("0")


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
        opening_balance = amount_field(entry, "openingBalance", context)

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
                                          incoming_folder, file_format, opening_balance))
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
        >>> accounts = load_bank_config(Path("~/otm-private/my_env/accounts-setup/bank-accounts.json").expanduser())
    """
    document = read_json_file(path)
    try:
        return parse_bank_config(document)
    except ValueError as exc:
        raise ValueError(f"'{path}': {exc}") from exc


_INSERT_BANK_ACCOUNT_SQL = """
    insert into bank.account (bank_account_type_id, description, open_date, close_date,
                              external_friendly_name, external_unique_identifier)
    values ((select t.bank_account_type_id from bank.account_type as t where t.bank_account_type = %(type)s::varchar),
            %(description)s::varchar, %(open_date)s::date, %(close_date)s::date,
            %(friendly_name)s::varchar, %(external_id)s::varchar)
    on conflict (description) do nothing
    returning bank_account_id
"""

# The ledger account may already exist (for example from the chart of accounts); it is then reused unchanged
_INSERT_LEDGER_ACCOUNT_SQL = """
    insert into books.account (account_type_id, account_code, description, open_date, close_date, bank_account_id)
    values ((select t.account_type_id from books.account_type as t where t.account_type = %(type)s::varchar),
            %(code)s::char(10), %(description)s::varchar, %(open_date)s::date, %(close_date)s::date,
            %(bank_account_id)s::int)
    on conflict (account_code) do nothing
    returning account_id
"""

_GET_LEDGER_ACCOUNT_SQL = "select account_id from books.account where account_code = %(code)s::char(10)"

_INSERT_LINK_SQL = """
    insert into bank.bank_account_gl_account_link (bank_account_id, account_id, is_default)
    values (%(bank_account_id)s::int, %(account_id)s::int, true)
"""

_GET_EQUITY_ACCOUNT_SQL = "select account_id from books.account where description = %(description)s::varchar"

_POST_OPENING_BALANCE_SQL = """
    select books.insert_gl_entry_basic(
        n_gl_type_id := 3::int2, -- system generated
        n_debit_account_id := %(debit_account_id)s::int,
        n_debit_amount := %(amount)s::numeric(16,2),
        n_credit_account_id := %(credit_account_id)s::int,
        n_credit_amount := %(amount)s::numeric(16,2),
        d_gl_date := %(gl_date)s::date,
        s_memo := %(memo)s::varchar,
        n_bank_account_id := %(bank_account_id)s::int,
        b_bank_account_is_debit := %(is_ledger_debited)s::boolean
    )
"""


def _post_opening_balance(cursor: "psycopg2.extensions.cursor", account: BankAccountConfig,
                          bank_account_id: int, ledger_account_id: int) -> None:
    """
    Posts a new bank account's opening balance to the general ledger.

    The entry is balanced against the Opening Balance Equity account and dated on the bank
    account's open date. The ledger row carries the bank account id so bank balances include it.
    Nothing is posted for a zero balance.

    Args:
        cursor: Open cursor inside the start-up data transaction.
        account: The configuration being seeded.
        bank_account_id: Primary key of the new bank account.
        ledger_account_id: Primary key of its ledger account.

    Returns:
        None

    Raises:
        ValueError: If a balance is declared but the Opening Balance Equity account does not exist.
        psycopg2.DatabaseError: If a statement fails.

    Example:
        >>> _post_opening_balance(cursor, account, 1, 2)
    """
    balance = account.opening_balance
    if balance == 0:
        return

    cursor.execute(_GET_EQUITY_ACCOUNT_SQL, {"description": OPENING_BALANCE_EQUITY_DESCRIPTION})
    equity = cursor.fetchone()
    if equity is None:
        raise ValueError(f"bank account '{account.description}': the '{OPENING_BALANCE_EQUITY_DESCRIPTION}' "
                         "ledger account is needed to post an opening balance; add it to chart-of-accounts.json.")

    # A positive balance debits an asset and credits a liability; a negative balance (overdrawn, in credit) reverses that
    is_ledger_debited = (account.ledger_account.account_type == "asset") == (balance > 0)
    cursor.execute(_POST_OPENING_BALANCE_SQL, {
        "debit_account_id": ledger_account_id if is_ledger_debited else equity[0],
        "credit_account_id": equity[0] if is_ledger_debited else ledger_account_id,
        "amount": abs(balance),
        "gl_date": account.open_date,
        "memo": OPENING_BALANCE_MEMO,
        "bank_account_id": bank_account_id,
        "is_ledger_debited": is_ledger_debited,
    })


def insert_missing_bank_accounts(cursor: "psycopg2.extensions.cursor", accounts: list[BankAccountConfig]) -> int:
    """
    Creates the bank accounts that do not exist yet, with their ledger account, link and opening balance.

    A bank account is matched on ``description``. One that already exists is skipped entirely
    (nothing is updated and no opening balance is posted), so the file only ever seeds a database.
    An existing ledger account with the same code is reused unchanged. The caller owns the
    transaction.

    Args:
        cursor: Open cursor inside the start-up data transaction.
        accounts: Validated configurations from load_bank_config.

    Returns:
        The number of bank accounts created.

    Raises:
        psycopg2.DatabaseError: If a statement fails, for example when a ledger description is
            already used by a different account code.
        ValueError: If an opening balance is declared but the Opening Balance Equity account is missing.

    Example:
        >>> created = insert_missing_bank_accounts(cursor, load_bank_config(Path("bank-accounts.json")))
    """
    created = 0
    for account in accounts:
        cursor.execute(_INSERT_BANK_ACCOUNT_SQL, {
            "type": account.account_type,
            "description": account.description,
            "open_date": account.open_date,
            "close_date": account.close_date,
            "friendly_name": account.external_friendly_name,
            "external_id": account.external_unique_identifier,
        })
        row = cursor.fetchone()
        if row is None:
            logger.info("  bank account '%s' already present", account.description)
            continue
        bank_account_id = row[0]

        ledger = account.ledger_account
        cursor.execute(_INSERT_LEDGER_ACCOUNT_SQL, {
            "type": ledger.account_type,
            "code": ledger.account_code,
            "description": ledger.description,
            "open_date": ledger.open_date,
            "close_date": ledger.close_date,
            "bank_account_id": bank_account_id,
        })
        row = cursor.fetchone()
        if row is None:
            cursor.execute(_GET_LEDGER_ACCOUNT_SQL, {"code": ledger.account_code})
            row = cursor.fetchone()
        ledger_account_id = row[0]

        cursor.execute(_INSERT_LINK_SQL, {"bank_account_id": bank_account_id, "account_id": ledger_account_id})
        _post_opening_balance(cursor, account, bank_account_id, ledger_account_id)
        created += 1
        logger.info("  bank account '%s' added -> ledger %s (%s), opening balance %s", account.description,
                    ledger.account_code, ledger.description, account.opening_balance)
    return created
