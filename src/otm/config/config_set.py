"""
Module: otm.config.config_set
Purpose: Loads, validates and applies an environment's start-up data.

The files live in ``<privatePath>\\accounts-setup``. They come from a start-up configuration set, a template folder
``template\\config-sets\\<set name>`` laid out like the private folder (``default-data``, ``test-data``, ...);
init-environment.ps1 ``-ConfigSet`` copies the chosen set into the private folder, whatever its name, so the private
folder always has the same layout. Each set is complete on its own and an environment starts from exactly one. A set
can ship sample bank files in its ``sample-bank-files`` folder, to try the import with. Nothing is seeded from sql/.

    bank-account-types.json     bank.account_type
    ledger-account-types.json   books.account_type
    gl-types.json               books.gl_type
    import-rule-types.json      bank.import_rule_type
    banks.json                  bank.bank, the banks files can be imported for
    bank-file-formats.json      bank.bank_file_format: which file formats each bank has, per kind of bank account (optional)
    chart-of-accounts.json      books.account (the starting chart of accounts)
    system-accounts.json        books.system_account: the account chosen for each role (optional)
    bank-accounts.json          bank.account, its ledger account, link and opening balance (optional)
    dates.json                  dimension.dates, the calendar the reports and Power BI use (optional)
    rules.json                  bank.import_rule, its matching criteria and accounts (optional)

This is initial data only. Applying is additive: rows that are missing are inserted, rows that
already exist are left untouched, and nothing is ever updated or deleted, so editing a file never
changes a deployed database. Changes to deployed data belong in the application, not here. See
environments/README.md.
"""
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

import psycopg2
from psycopg2 import sql

from otm.config.bank_config import (CONFIG_FILE_NAME as BANK_ACCOUNTS_FILE, BankAccountConfig, insert_missing_bank_accounts,
                                    load_bank_config)
from otm.config.bank_formats_config import (FILE_NAME as BANK_FILE_FORMATS_FILE, BankFileFormatConfig,
                                            insert_missing_bank_file_formats, load_bank_file_formats)
from otm.config.fields import date_field, read_json_file, text_field
from otm.config.rules_config import RULES_FILE_NAME, RuleConfig, insert_missing_rules, load_rules

logger = logging.getLogger(__name__)

SETUP_FOLDER = "accounts-setup"
CHART_OF_ACCOUNTS_FILE = "chart-of-accounts.json"
SYSTEM_ACCOUNTS_FILE = "system-accounts.json"
DATES_FILE = "dates.json"
DEFAULT_CLOSE_DATE = "2099-12-31"
SYSTEM_ACCOUNT_ROLES = ("cash_in_transit",)
_MAX_SMALLINT = 32767
_MAX_ACCOUNT_ID = 2147483647
_MAX_TEXT_LENGTH = 50


@dataclass(frozen=True)
class LookupSpec:
    """Describes one JSON file of ``id``/``name``/``description`` rows and the table it feeds."""
    file_name: str
    root_key: str
    schema: str
    table: str
    id_column: str
    name_column: str
    description_length: int = _MAX_TEXT_LENGTH


LOOKUPS = (
    LookupSpec("bank-account-types.json", "bankAccountTypes", "bank", "account_type",
               "bank_account_type_id", "bank_account_type"),
    LookupSpec("ledger-account-types.json", "ledgerAccountTypes", "books", "account_type",
               "account_type_id", "account_type"),
    LookupSpec("gl-types.json", "glTypes", "books", "gl_type", "gl_type_id", "gl_type"),
    LookupSpec("import-rule-types.json", "importRuleTypes", "bank", "import_rule_type",
               "import_rule_type_id", "import_rule_type", description_length=2000),
    LookupSpec("banks.json", "banks", "bank", "bank", "bank_id", "bank"),
)


@dataclass
class LookupRow:
    """One row of a lookup table."""
    row_id: int
    name: str
    description: str


@dataclass
class ChartAccount:
    """One account of the starting chart of accounts."""
    account_id: Optional[int]  # explicit id, for accounts that code refers to by primary key
    code: str
    type_name: str
    description: str
    open_date: date
    close_date: date


@dataclass
class SystemAccount:
    """The chart account chosen for one system role (see Setup > System accounts)."""
    role: str
    account: str  # description of the chart account


@dataclass
class DatesRange:
    """The first and last day of the dimension.dates calendar."""
    start_date: date
    end_date: date


@dataclass
class ConfigSet:
    """All validated data of one configuration set."""
    lookups: dict[str, list[LookupRow]]  # keyed by LookupSpec.file_name
    chart_of_accounts: list[ChartAccount]
    bank_accounts: list[BankAccountConfig] = field(default_factory=list)
    system_accounts: list[SystemAccount] = field(default_factory=list)
    dates: Optional[DatesRange] = None
    rules: list[RuleConfig] = field(default_factory=list)
    bank_file_formats: list[BankFileFormatConfig] = field(default_factory=list)

def _entries(data: object, root_key: str) -> list:
    """Returns the non-empty list under ``root_key``."""
    entries = data.get(root_key) if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"The file must contain a non-empty '{root_key}' list.")
    return entries


def _int_field(entry: dict, key: str, context: str, maximum: int, required: bool) -> Optional[int]:
    """Reads a non-negative integer field no larger than ``maximum``."""
    value = entry.get(key)
    if value is None:
        if required:
            raise ValueError(f"{context}: '{key}' is required.")
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= maximum:
        raise ValueError(f"{context}: '{key}' must be a whole number from 0 to {maximum}, got '{value}'.")
    return value


def _check_unique(seen: set, value: object, what: str, context: str) -> None:
    """Rejects a repeated value within one file."""
    key = value.lower() if isinstance(value, str) else value
    if key in seen:
        raise ValueError(f"{context}: duplicate {what} '{value}'.")
    seen.add(key)


def parse_lookup(data: object, spec: LookupSpec) -> list[LookupRow]:
    """
    Validates the content of a lookup-table JSON file.

    Args:
        data: The decoded JSON document.
        spec: The file's description.

    Returns:
        One LookupRow per entry, in file order.

    Raises:
        ValueError: If the list is missing or empty, or an entry has a bad or duplicate value.

    Example:
        >>> spec = LOOKUPS[1]
        >>> parse_lookup({"ledgerAccountTypes": [{"id": 0, "name": "unknown", "description": "Unknown"}]}, spec)[0].name
        'unknown'
    """
    rows: list[LookupRow] = []
    seen_ids: set = set()
    seen_names: set = set()
    seen_descriptions: set = set()
    for index, entry in enumerate(_entries(data, spec.root_key), start=1):
        context = f"{spec.root_key}[{index}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{context} must be an object.")
        row_id = _int_field(entry, "id", context, _MAX_SMALLINT, required=True)
        name = text_field(entry, "name", context, _MAX_TEXT_LENGTH)
        description = text_field(entry, "description", context, spec.description_length)
        _check_unique(seen_ids, row_id, "id", context)
        _check_unique(seen_names, name, "name", context)
        _check_unique(seen_descriptions, description, "description", context)
        rows.append(LookupRow(row_id, name, description))
    return rows


def parse_chart_of_accounts(data: object) -> list[ChartAccount]:
    """
    Validates the content of chart-of-accounts.json.

    Args:
        data: The decoded JSON document.

    Returns:
        One ChartAccount per entry, in file order.

    Raises:
        ValueError: If the list is missing or empty, or an entry has a bad or duplicate value.

    Example:
        >>> parse_chart_of_accounts({"accounts": [{"code": "10001", "type": "asset",
        ...     "description": "Cash", "openDate": "2017-01-01"}]})[0].description
        'Cash'
    """
    accounts: list[ChartAccount] = []
    seen_ids: set = set()
    seen_codes: set = set()
    seen_descriptions: set = set()
    for index, entry in enumerate(_entries(data, "accounts"), start=1):
        context = f"accounts[{index}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{context} must be an object.")
        account_id = _int_field(entry, "id", context, _MAX_ACCOUNT_ID, required=False)
        code = text_field(entry, "code", context, 10)
        context = f"account '{code}'"
        description = text_field(entry, "description", context, _MAX_TEXT_LENGTH)
        open_date = date_field(entry, "openDate", context)
        close_date = date_field(entry, "closeDate", context, DEFAULT_CLOSE_DATE)
        if close_date < open_date:
            raise ValueError(f"{context}: 'closeDate' is before 'openDate'.")
        if account_id is not None:
            _check_unique(seen_ids, account_id, "id", context)
        _check_unique(seen_codes, code, "code", context)
        _check_unique(seen_descriptions, description, "description", context)
        accounts.append(ChartAccount(account_id, code, text_field(entry, "type", context, _MAX_TEXT_LENGTH),
                                     description, open_date, close_date))
    return accounts


def parse_system_accounts(data: object) -> list[SystemAccount]:
    """
    Validates the content of system-accounts.json.

    Args:
        data: The decoded JSON document: ``{"systemAccounts": [{"role": ..., "account": ...}]}``.

    Returns:
        One SystemAccount per entry, in file order.

    Raises:
        ValueError: If the list is missing, a role is unknown or repeated, or an account is not named.

    Example:
        >>> parse_system_accounts({"systemAccounts": [{"role": "cash_in_transit",
        ...     "account": "Cash in Transit"}]})[0].account
        'Cash in Transit'
    """
    accounts: list[SystemAccount] = []
    seen: set = set()
    for index, entry in enumerate(_entries(data, "systemAccounts"), start=1):
        context = f"systemAccounts[{index}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{context} must be an object.")
        role = text_field(entry, "role", context, _MAX_TEXT_LENGTH)
        if role not in SYSTEM_ACCOUNT_ROLES:
            raise ValueError(f"{context}: 'role' must be one of {', '.join(SYSTEM_ACCOUNT_ROLES)}, got '{role}'.")
        _check_unique(seen, role, "role", context)
        accounts.append(SystemAccount(role, text_field(entry, "account", context, _MAX_TEXT_LENGTH)))
    return accounts


def parse_dates(data: object) -> DatesRange:
    """
    Validates the content of dates.json.

    Args:
        data: The decoded JSON document: ``{"startDate": "YYYY-MM-DD", "endDate": "YYYY-MM-DD"}``.

    Returns:
        The range of days to add to dimension.dates.

    Raises:
        ValueError: If a date is missing or invalid, or the end is before the start.

    Example:
        >>> parse_dates({"startDate": "2016-01-01", "endDate": "2050-01-01"}).end_date.year
        2050
    """
    if not isinstance(data, dict):
        raise ValueError("The file must contain an object with 'startDate' and 'endDate'.")
    start_date = date_field(data, "startDate", "dates")
    end_date = date_field(data, "endDate", "dates")
    if end_date < start_date:
        raise ValueError("dates: 'endDate' is before 'startDate'.")
    return DatesRange(start_date, end_date)


def load_config_set(folder: Path) -> ConfigSet:
    """
    Reads and validates every file of a configuration set folder.

    Args:
        folder: The configuration set's folder in the environment's private folder, ``accounts-setup``.

    Returns:
        The validated data.

    Raises:
        FileNotFoundError: If the folder or one of its required files is missing.
        ValueError: If a file is invalid JSON or fails validation. The message names the file.

    Example:
        >>> data = load_config_set(Path("~/otm-private/my_env/accounts-setup").expanduser())
    """
    if not folder.is_dir():
        raise FileNotFoundError(f"Configuration set folder not found: {folder}")

    def read(path: Path, parse):
        try:
            return parse(read_json_file(path))
        except ValueError as exc:
            raise ValueError(f"'{path}': {exc}") from exc

    lookups = {spec.file_name: read(folder / spec.file_name, lambda data, spec=spec: parse_lookup(data, spec))
               for spec in LOOKUPS}
    chart = read(folder / CHART_OF_ACCOUNTS_FILE, parse_chart_of_accounts)

    # The remaining files are optional
    system_path = folder / SYSTEM_ACCOUNTS_FILE
    system_accounts = read(system_path, parse_system_accounts) if system_path.is_file() else []
    bank_accounts_path = folder / BANK_ACCOUNTS_FILE
    bank_accounts = load_bank_config(bank_accounts_path) if bank_accounts_path.is_file() else []
    dates_path = folder / DATES_FILE
    dates = read(dates_path, parse_dates) if dates_path.is_file() else None
    rules_path = folder / RULES_FILE_NAME
    rules = load_rules(rules_path) if rules_path.is_file() else []
    formats_path = folder / BANK_FILE_FORMATS_FILE
    bank_file_formats = load_bank_file_formats(formats_path) if formats_path.is_file() else []

    bank_names = {row.name for row in lookups["banks.json"]}
    for account in bank_accounts:
        if account.bank not in bank_names:
            raise ValueError(f"'{folder / BANK_ACCOUNTS_FILE}': bank account '{account.description}': unknown bank "
                             f"'{account.bank}'. Banks in banks.json: {', '.join(sorted(bank_names))}.")
    for link in bank_file_formats:
        if link.bank not in bank_names:
            raise ValueError(f"'{formats_path}': unknown bank '{link.bank}'. "
                             f"Banks in banks.json: {', '.join(sorted(bank_names))}.")
    return ConfigSet(lookups, chart, bank_accounts, system_accounts, dates, rules, bank_file_formats)


_INSERT_SYSTEM_ACCOUNT_SQL = """
    insert into books.system_account (system_account_role, account_id)
    select %(role)s::varchar, a.account_id from books.account a where a.description = %(account)s::varchar
    on conflict (system_account_role) do nothing
"""

_INSERT_DATES_SQL = """
    insert into dimension.dates (datekey, year, month_number, month_text, month_year_text, month_year_date)
    select d.day::date, date_part('year', d.day), date_part('month', d.day), to_char(d.day, 'Mon'),
        to_char(d.day, 'Mon YYYY'), (date_trunc('month', d.day) + interval '1 month - 1 day')::date
    from generate_series(%(start_date)s::timestamp, %(end_date)s::timestamp, interval '1 day') as d(day)
    on conflict (datekey) do nothing
"""


_INSERT_CHART_ACCOUNT_SQL = """
    insert into books.account (account_type_id, account_code, description, open_date, close_date, bank_account_id)
    values (%(type_id)s::smallint, %(code)s::char(10), %(description)s::varchar,
            %(open_date)s::date, %(close_date)s::date, null)
    on conflict do nothing
"""

# Account ids are normally generated; an explicit id is used only for accounts referenced by primary key
_INSERT_CHART_ACCOUNT_WITH_ID_SQL = """
    insert into books.account (account_id, account_type_id, account_code, description, open_date, close_date, bank_account_id)
    values (%(account_id)s::int, %(type_id)s::smallint, %(code)s::char(10), %(description)s::varchar,
            %(open_date)s::date, %(close_date)s::date, null)
    on conflict do nothing
"""


def _insert_chart_accounts(cursor, accounts: list[ChartAccount]) -> int:
    """
    Inserts the chart accounts that are missing.

    Args:
        cursor: A cursor in the applying transaction.
        accounts: The accounts to add.

    Returns:
        How many were added.

    Raises:
        ValueError: If an account names a ledger account type that does not exist.

    Example:
        >>> added = _insert_chart_accounts(cursor, data.chart_of_accounts)
    """
    cursor.execute("select account_type, account_type_id from books.account_type")
    type_ids = dict(cursor.fetchall())
    added = 0
    for account in accounts:
        if account.type_name not in type_ids:
            raise ValueError(f"Account '{account.code}': unknown ledger account type '{account.type_name}'. "
                             f"Known types: {', '.join(sorted(type_ids))}.")
        params = {"account_id": account.account_id, "type_id": type_ids[account.type_name], "code": account.code,
                  "description": account.description, "open_date": account.open_date,
                  "close_date": account.close_date}
        cursor.execute(_INSERT_CHART_ACCOUNT_SQL if account.account_id is None
                       else _INSERT_CHART_ACCOUNT_WITH_ID_SQL, params)
        added += cursor.rowcount
    return added


def apply_config_set(connection: "psycopg2.extensions.connection", data: ConfigSet) -> None:
    """
    Inserts the missing default rows in one transaction: lookup tables, the chart of accounts, the system
    accounts, bank accounts, the dates calendar, then import rules.

    Rows that already exist (by id, name, description, account code or, for rules, what they match) are skipped
    and never changed. Bank accounts need the ledger account types and the Opening Balance Equity account,
    and rules need the rule types, accounts and bank accounts; a bank account that already exists is skipped
    entirely, opening balance included.

    Args:
        connection: Open psycopg2 connection to the environment's database.
        data: Validated data from load_config_set.

    Returns:
        None

    Raises:
        ValueError: If an account names a ledger account type that does not exist.
        psycopg2.DatabaseError: If a statement fails. Everything is rolled back.

    Example:
        >>> apply_config_set(connection, load_config_set(Path("accounts-setup")))
    """
    cursor = None
    try:
        cursor = connection.cursor()
        for spec in LOOKUPS:
            statement = sql.SQL(
                "insert into {table} ({id_column}, {name_column}, description) "
                "values (%(id)s::smallint, %(name)s::varchar, %(description)s::varchar) on conflict do nothing"
            ).format(table=sql.Identifier(spec.schema, spec.table), id_column=sql.Identifier(spec.id_column),
                     name_column=sql.Identifier(spec.name_column))
            rows = data.lookups[spec.file_name]
            added = 0
            for row in rows:
                cursor.execute(statement, {"id": row.row_id, "name": row.name, "description": row.description})
                added += cursor.rowcount
            logger.info("  %s.%s: %d added, %d already present", spec.schema, spec.table, added, len(rows) - added)

        added = _insert_chart_accounts(cursor, data.chart_of_accounts)
        logger.info("  books.account (chart of accounts): %d added, %d already present",
                    added, len(data.chart_of_accounts) - added)

        # The role is only set when the chart has the named account, and never changed once chosen
        added = 0
        for system_account in data.system_accounts:
            cursor.execute(_INSERT_SYSTEM_ACCOUNT_SQL, {"role": system_account.role, "account": system_account.account})
            added += cursor.rowcount
            cursor.execute("select 1 from books.system_account where system_account_role = %(role)s::varchar",
                           {"role": system_account.role})
            if cursor.fetchone() is None:
                logger.warning("  system account '%s': the chart of accounts has no account named '%s'; choose one "
                               "in Setup > System accounts", system_account.role, system_account.account)
        logger.info("  books.system_account: %d added, %d already present",
                    added, len(data.system_accounts) - added)

        added = insert_missing_bank_file_formats(cursor, data.bank_file_formats)
        logger.info("  bank.bank_file_format: %d added, %d already present", added, len(data.bank_file_formats) - added)

        added = insert_missing_bank_accounts(cursor, data.bank_accounts)
        logger.info("  bank.account: %d added, %d already present", added, len(data.bank_accounts) - added)

        if data.dates is not None:
            cursor.execute(_INSERT_DATES_SQL, {"start_date": data.dates.start_date, "end_date": data.dates.end_date})
            logger.info("  dimension.dates: %d added", cursor.rowcount)

        # Rules last: they name the types, chart accounts, system account and bank accounts added above
        added = insert_missing_rules(cursor, data.rules)
        logger.info("  bank.import_rule: %d added, %d already present", added, len(data.rules) - added)
        connection.commit()
    except psycopg2.DatabaseError as exc:
        connection.rollback()
        logger.error("Database error applying the configuration set: %s", exc)
        raise
    except Exception:
        connection.rollback()
        logger.error("Error applying the configuration set", exc_info=True)
        raise
    finally:
        if cursor:
            cursor.close()
