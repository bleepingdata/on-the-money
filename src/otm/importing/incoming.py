"""
Module: otm.importing.incoming
Purpose: Finds, dispatches and archives bank files for the environment's incoming folders.

Each bank account in the environment's configuration set's ``bank-accounts.json`` (``default-data``, ``test-data``, ...) that has an ``incomingFolder`` is imported from it. New
files copied there are imported, then moved to a ``processed`` sub-folder of the same folder.
"""
import logging
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

from otm.config.environment import BankAccountMapping, EnvironmentSettings, open_connection

logger = logging.getLogger(__name__)

PROCESSED_FOLDER = "processed"
_FORMAT_BY_EXTENSION = {".ofx": "ofx", ".qfx": "ofx", ".xls": "anz_excel", ".xlsx": "anz_excel"}


def resolve_format(account: BankAccountMapping, file_path: Path) -> Optional[str]:
    """
    Returns the file format for a file: the account's configured format, else inferred from the extension.

    Returns:
        One of otm.config.bank_config.FILE_FORMATS, or None if the extension is not supported.
    """
    return account.file_format or _FORMAT_BY_EXTENSION.get(file_path.suffix.lower())


def pending_files(account: BankAccountMapping) -> list[Path]:
    """
    Lists importable files waiting in an account's incoming folder (not its sub-folders), by name.

    Args:
        account: The bank account mapping.

    Returns:
        Sorted list of file paths; the folder is created if missing.
    """
    account.incoming_folder.mkdir(parents=True, exist_ok=True)
    files = [p for p in account.incoming_folder.iterdir()
             if p.is_file() and resolve_format(account, p) is not None]
    return sorted(files, key=lambda p: p.name.lower())


def archive_file(file_path: Path, account: BankAccountMapping) -> Path:
    """
    Moves a processed file into the account's ``processed`` sub-folder.

    A timestamp is added to the name if a file with the same name was already archived.

    Returns:
        The archived file's path.
    """
    processed = account.incoming_folder / PROCESSED_FOLDER
    processed.mkdir(parents=True, exist_ok=True)
    target = processed / file_path.name
    if target.exists():
        target = processed / f"{file_path.stem}_{datetime.now():%Y%m%d%H%M%S}{file_path.suffix}"
    shutil.copy2(file_path, target)
    file_path.unlink()
    return target


def find_account_for_file(settings: EnvironmentSettings, file_path: Path) -> Optional[BankAccountMapping]:
    """Returns the mapped account whose incoming folder (or its processed sub-folder) holds the file."""
    resolved = file_path.resolve()
    for account in settings.bank_accounts:
        if account.incoming_folder in resolved.parents:
            return account
    return None


def locate_file(settings: EnvironmentSettings, file_name: str) -> Path:
    """
    Resolves a file given by path, or by bare name searched under the mapped incoming folders.

    Args:
        settings: Environment settings.
        file_name: Existing path, or a file name.

    Returns:
        The file's path.

    Raises:
        FileNotFoundError: If not found, or the name matches several files.
    """
    candidate = Path(file_name)
    if candidate.is_file():
        return candidate
    matches = [p for account in settings.bank_accounts if account.incoming_folder.is_dir()
               for p in account.incoming_folder.rglob(candidate.name) if p.is_file()]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise FileNotFoundError(f"'{file_name}' matches several files: {', '.join(str(m) for m in matches)}")
    raise FileNotFoundError(f"Unable to find file '{file_name}'")


def import_file(settings: EnvironmentSettings, file_path: Path, account: BankAccountMapping,
                overwrite: bool = False) -> None:
    """
    Imports one file into an account using the importer for its format, in a single transaction.

    Importers are loaded on demand so only the libraries for the formats in use are needed. The file is parsed
    before the database is touched; the load is committed only if every step succeeds.

    Args:
        overwrite: Replace transactions the file duplicates instead of failing the import.

    Raises:
        ValueError: If the format is unsupported, or the file duplicates transactions and overwrite is False.
    """
    file_format = resolve_format(account, file_path)
    if file_format == "ofx":
        from otm.importing.ofx import load_ofx, parse_ofx
        parsed = parse_ofx(file_path.read_bytes())

        def load(connection):
            return load_ofx(connection, parsed, account.description, overwrite=overwrite)
    elif file_format in ("anz_excel", "anz_mortgage_excel"):
        from otm.importing.excel import load_anz_excel, parse_anz_excel
        mortgage = file_format == "anz_mortgage_excel"
        parsed = parse_anz_excel(file_path.read_bytes(), mortgage=mortgage)

        def load(connection):
            return load_anz_excel(connection, parsed, account.description, mortgage=mortgage, overwrite=overwrite)
    else:
        raise ValueError(f"Unsupported file type for '{file_path.name}'")

    connection = open_connection(settings)
    try:
        load(connection)
        connection.commit()
    except Exception:
        connection.rollback()
        logger.exception("Import failed for %s", file_path.name)
        raise
    finally:
        connection.close()
