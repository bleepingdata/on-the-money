"""
Module: otm.config.export
Purpose: Builds a portable copy of an environment's configuration, so it can be moved to a new environment.

The documents are the same accounts-setup JSON files that ``python -m otm apply-config`` reads
(bank-account-types.json, ledger-account-types.json, gl-types.json, banks.json, chart-of-accounts.json,
bank-accounts.json, bank-file-formats.json and rules.json), built from what is in the database now. They are put in a zip
file under ``accounts-setup/``: unzip it into the new environment's private folder and deploy. Nothing in the
private folder is overwritten, and bank transactions and the ledger entries they made are not part of the
configuration, so they are not exported. A bank account's opening balance is.

The zip holds private information (bank account names, numbers and rules): keep it private.
"""
import io
import json
import logging
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Optional

from otm.config.bank_config import (CONFIG_FILE_NAME as BANK_ACCOUNTS_FILE, DEFAULT_CLOSE_DATE, OPENING_BALANCE_MEMO,
                                    parse_bank_config)
from otm.config.bank_formats_config import FILE_NAME as BANK_FILE_FORMATS_FILE, parse_bank_file_formats
from otm.config.config_set import (CHART_OF_ACCOUNTS_FILE, DATES_FILE, LOOKUPS, SYSTEM_ACCOUNTS_FILE, LookupSpec,
                                     parse_chart_of_accounts, parse_dates, parse_lookup, parse_system_accounts)
from otm.config.rules_config import KIND_TO_TYPE, RULES_FILE_NAME, export_rules, parse_rules

logger = logging.getLogger(__name__)

ZIP_FOLDER = "accounts-setup"
_IMPORT_RULE_TYPES = next(spec for spec in LOOKUPS if spec.table == "import_rule_type")
_README = """On The Money configuration export

Unzip this file into the private folder of the new environment (the folder named by privatePath in
environments\\<name>.json), so the files end up in <privatePath>\\accounts-setup\\, then run deploy.ps1.
Bank files are not part of the configuration: import them with the web app (Banking > Import bank files) or
python -m otm import.

These files describe the configuration only: account types, banks and the file formats they support, the chart of
accounts, system accounts, bank accounts
(with their opening balances), the dates calendar and import rules. Bank transactions and the ledger entries they made
are not included.
They hold private information. Keep this zip private and delete it when it is no longer needed.
"""


def _lookup_document(cursor: "psycopg2.extensions.cursor", spec: LookupSpec) -> dict:
    """
    Reads one lookup table as its accounts-setup document.

    Args:
        cursor: Open psycopg2 cursor.
        spec: Which table and file.

    Returns:
        The document, for example ``{"glTypes": [{"id": 1, "name": ..., "description": ...}]}``.

    Raises:
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> _lookup_document(cursor, LOOKUPS[2])["glTypes"][0]["name"]
        'journal-entry'
    """
    cursor.execute(f"select {spec.id_column}, {spec.name_column}, description "
                   f"from {spec.schema}.{spec.table} order by {spec.id_column}")
    return {spec.root_key: [{"id": row[0], "name": row[1], "description": row[2]} for row in cursor.fetchall()]}


def _chart_document(cursor: "psycopg2.extensions.cursor") -> dict:
    """
    Reads the chart of accounts, leaving out the ledger accounts of bank accounts (bank-accounts.json holds those).

    Args:
        cursor: Open psycopg2 cursor.

    Returns:
        The chart-of-accounts.json document. Only account 0 keeps its id: other ids are generated.

    Raises:
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> _chart_document(cursor)["accounts"][0]["description"]
        'unknown account'
    """
    cursor.execute("""
        select a.account_id, trim(a.account_code), t.account_type, a.description, a.open_date, a.close_date
        from books.account a
            inner join books.account_type t on a.account_type_id = t.account_type_id
        where not exists (select 1 from bank.bank_account_gl_account_link l where l.account_id = a.account_id)
        order by a.account_code, a.account_id""")
    accounts = []
    for account_id, code, account_type, description, open_date, close_date in cursor.fetchall():
        entry: dict = {"code": code, "type": account_type, "description": description,
                       "openDate": open_date.isoformat()}
        if account_id == 0:
            entry = {"id": 0, **entry}
        if close_date.isoformat() != DEFAULT_CLOSE_DATE:
            entry["closeDate"] = close_date.isoformat()
        accounts.append(entry)
    return {"accounts": accounts}


def _bank_accounts_document(cursor: "psycopg2.extensions.cursor") -> Optional[dict]:
    """
    Reads the bank accounts with their ledger accounts and opening balances.

    Args:
        cursor: Open psycopg2 cursor.

    Returns:
        The bank-accounts.json document, or None when there are no bank accounts.

    Raises:
        psycopg2.DatabaseError: If a query fails.

    Example:
        >>> _bank_accounts_document(cursor)["bankAccounts"][0]["ledgerAccount"]["accountCode"]
        '10101'
    """
    cursor.execute("""
        select ba.bank_account_id, ba.description, bt.bank_account_type, ba.open_date, ba.close_date,
            ba.external_friendly_name, ba.external_unique_identifier,
            trim(a.account_code), a.description, at.account_type, a.open_date, a.close_date,
            -- The balance as the bank shows it: money held for an asset, money owed for a liability
            (select coalesce(sum(case when at.account_type = 'asset' then gl.debit_amount - gl.credit_amount
                                      else gl.credit_amount - gl.debit_amount end), 0)
             from books.general_ledger gl
             where gl.account_id = a.account_id and gl.memo = %(memo)s::varchar),
            bk.bank
        from bank.account ba
            inner join bank.bank bk on bk.bank_id = ba.bank_id
            inner join bank.account_type bt on ba.bank_account_type_id = bt.bank_account_type_id
            inner join bank.bank_account_gl_account_link l on l.bank_account_id = ba.bank_account_id and l.is_default
            inner join books.account a on a.account_id = l.account_id
            inner join books.account_type at on a.account_type_id = at.account_type_id
        order by ba.bank_account_id""", {"memo": OPENING_BALANCE_MEMO})
    rows = cursor.fetchall()
    if not rows:
        return None

    accounts = []
    for (_, description, account_type, open_date, close_date, friendly_name, external_id, code, ledger_description,
         ledger_type, ledger_open, ledger_close, balance, bank) in rows:
        entry: dict = {"description": description, "type": account_type, "bank": bank,
                       "openDate": open_date.isoformat()}
        if close_date.isoformat() != DEFAULT_CLOSE_DATE:
            entry["closeDate"] = close_date.isoformat()
        if friendly_name:
            entry["externalFriendlyName"] = friendly_name
        if external_id:
            entry["externalUniqueIdentifier"] = external_id
        ledger: dict = {"accountCode": code, "accountType": ledger_type}
        if ledger_description != description:
            ledger["description"] = ledger_description
        if ledger_open != open_date:
            ledger["openDate"] = ledger_open.isoformat()
        if ledger_close != close_date:
            ledger["closeDate"] = ledger_close.isoformat()
        entry["ledgerAccount"] = ledger
        if balance != 0:
            entry["openingBalance"] = float(Decimal(balance).quantize(Decimal("0.01")))
        accounts.append(entry)
    return {"bankAccounts": accounts}


def _bank_file_formats_document(cursor: "psycopg2.extensions.cursor") -> Optional[dict]:
    """
    Reads which file formats each bank has, per kind of bank account.

    Args:
        cursor: Open psycopg2 cursor.

    Returns:
        The bank-file-formats.json document, or None when no format is linked.

    Raises:
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> _bank_file_formats_document(cursor)["bankFileFormats"][0]["fileFormat"]
        'ofx'
    """
    cursor.execute("""
        select b.bank, t.bank_account_type, f.file_format
        from bank.bank_file_format f
            inner join bank.bank b on b.bank_id = f.bank_id
            inner join bank.account_type t on t.bank_account_type_id = f.bank_account_type_id
        order by b.bank_id, t.bank_account_type_id, f.file_format""")
    links = [{"bank": bank, "accountType": account_type, "fileFormat": file_format}
             for bank, account_type, file_format in cursor.fetchall()]
    return {"bankFileFormats": links} if links else None


def export_configuration(cursor: "psycopg2.extensions.cursor") -> tuple[dict[str, dict], list[str]]:
    """
    Builds every configuration document from the database and checks that the loaders accept them.

    Args:
        cursor: Open psycopg2 cursor.

    Returns:
        (file name -> document, messages about rules that could not be exported).

    Raises:
        ValueError: If the exported data would not pass the accounts-setup validation (for example two
            lookup rows with the same description).
        psycopg2.DatabaseError: If a query fails.

    Example:
        >>> documents, skipped = export_configuration(cursor)
        >>> sorted(documents)[0]
        'bank-account-types.json'
    """
    documents: dict[str, dict] = {}
    for spec in LOOKUPS:
        documents[spec.file_name] = _lookup_document(cursor, spec)
    # Retired rule types stay in old databases for the rules that use them; they are not exported
    supported = {"unknown", *KIND_TO_TYPE.values()}
    spec = _IMPORT_RULE_TYPES
    documents[spec.file_name][spec.root_key] = [row for row in documents[spec.file_name][spec.root_key]
                                                if row["name"] in supported]
    documents[CHART_OF_ACCOUNTS_FILE] = _chart_document(cursor)
    cursor.execute("select sa.system_account_role, a.description from books.system_account sa "
                   "join books.account a on a.account_id = sa.account_id order by sa.system_account_role")
    system_accounts = [{"role": role, "account": account} for role, account in cursor.fetchall()]
    if system_accounts:
        documents[SYSTEM_ACCOUNTS_FILE] = {"systemAccounts": system_accounts}
    bank_accounts = _bank_accounts_document(cursor)
    if bank_accounts is not None:
        documents[BANK_ACCOUNTS_FILE] = bank_accounts
    bank_file_formats = _bank_file_formats_document(cursor)
    if bank_file_formats is not None:
        documents[BANK_FILE_FORMATS_FILE] = bank_file_formats
    cursor.execute("select min(datekey), max(datekey) from dimension.dates")
    first_day, last_day = cursor.fetchone()
    if first_day is not None:
        documents[DATES_FILE] = {"startDate": first_day.isoformat(), "endDate": last_day.isoformat()}
    rules, skipped = export_rules(cursor)
    documents[RULES_FILE_NAME] = rules

    # What is written must load again, or the new environment's deploy would fail
    for spec in LOOKUPS:
        parse_lookup(documents[spec.file_name], spec)
    parse_chart_of_accounts(documents[CHART_OF_ACCOUNTS_FILE])
    if system_accounts:
        parse_system_accounts(documents[SYSTEM_ACCOUNTS_FILE])
    if bank_accounts is not None:
        parse_bank_config(bank_accounts)
    if bank_file_formats is not None:
        parse_bank_file_formats(bank_file_formats)
    if first_day is not None:
        parse_dates(documents[DATES_FILE])
    parse_rules(rules)
    return documents, skipped


def build_zip(documents: dict[str, dict]) -> bytes:
    """
    Packs the documents (and a short README) into a zip, under ``accounts-setup/``.

    Args:
        documents: File name -> document, from export_configuration.

    Returns:
        The zip file content.

    Raises:
        None

    Example:
        >>> zipfile.ZipFile(io.BytesIO(build_zip({"rules.json": {"rules": []}}))).namelist()
        ['accounts-setup/rules.json', 'README.txt']
    """
    buffer = io.BytesIO()
    stamp = date.today().timetuple()[:3] + (0, 0, 0)
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, document in documents.items():
            info = zipfile.ZipInfo(f"{ZIP_FOLDER}/{name}", stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, json.dumps(document, indent=2, ensure_ascii=False) + "\n")
        readme = zipfile.ZipInfo("README.txt", stamp)
        readme.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(readme, _README)
    return buffer.getvalue()


def write_zip(path: Path, content: bytes) -> None:
    """
    Writes the zip to a new file; an existing file is never overwritten.

    Args:
        path: Where to write.
        content: The zip, from build_zip.

    Returns:
        None

    Raises:
        FileExistsError: If the file already exists.
        OSError: If the file cannot be written.

    Example:
        >>> write_zip(Path("my_env-config.zip"), build_zip(documents))
    """
    with open(path, "xb") as handle:
        handle.write(content)
