"""
Module: otm.config.environment
Purpose: Resolves a named environment into database connection settings and the bank-account
    incoming folders used by the bank file import scripts.

An environment is a git-ignored ``environments/*.json`` file with ``name`` and ``privatePath``.
Connection details are read from ``connection_strings.py`` in the private folder, which is parsed
with ``ast`` and never executed. The bank accounts that have an incoming folder come from the
private folder's configuration set folder (``default-data\bank-accounts.json``, ``test-data\bank-accounts.json``). See environments/README.md.
"""
import ast
import getpass
import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import psycopg2

from otm.config.bank_config import CONFIG_FILE_NAME, FILE_FORMATS, load_bank_config
from otm.config.config_set import bank_config_files

logger = logging.getLogger(__name__)

_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_PLACEHOLDER_PASSWORD = "CHANGE_ME"
__all__ = ["BankAccountMapping", "EnvironmentSettings", "FILE_FORMATS", "ensure_password", "load_environment",
           "open_connection"]


@dataclass
class BankAccountMapping:
    """Maps a bank.account description to the folder where its new bank files are dropped."""
    description: str
    incoming_folder: Path
    file_format: Optional[str] = None


@dataclass
class EnvironmentSettings:
    """Database connection settings and bank account folders for one environment."""
    name: str
    database: str
    username: str
    password: str
    host: str
    port: int
    private_path: Path
    bank_accounts: list[BankAccountMapping] = field(default_factory=list)


def _environment_roots() -> list[Path]:
    """
    Returns the folders that may contain environment JSON files.

    The deployed layout (<AppPath>/environments, copied by deploy.ps1, next to the otm package) and
    the repository layout (<repo>/environments, with the package under <repo>/src) are both supported.
    """
    package_parents = Path(__file__).resolve().parents
    return [package_parents[2] / "environments", package_parents[3] / "environments"]


def _find_environment_file(name: str) -> Path:
    """
    Finds the environment JSON file whose ``name`` (or file stem) matches.

    Args:
        name: Environment name.

    Returns:
        Path to the matching JSON file.

    Raises:
        ValueError: If no file or more than one file matches.
    """
    matches: list[Path] = []
    available: list[str] = []
    for root in _environment_roots():
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON in '{path}': {exc}") from exc
            env_name = str(data.get("name") or path.stem)
            available.append(env_name)
            if env_name == name:
                matches.append(path)

    if not matches:
        raise ValueError(
            f"No environment '{name}' found. Available: {', '.join(sorted(set(available))) or '(none)'}. "
            "See environments/README.md."
        )
    if len(matches) > 1:
        raise ValueError(f"Environment '{name}' is ambiguous: {', '.join(str(m) for m in matches)}")
    return matches[0]


def _read_python_assignments(path: Path) -> dict[str, object]:
    """Reads simple ``name = literal`` assignments from a Python file without executing it."""
    values: dict[str, object] = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                values[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                continue
    return values


def _load_bank_accounts(private_path: Path) -> list[BankAccountMapping]:
    """
    Reads the ``bank-accounts.json`` of each configuration set folder (``default-data``, ``test-data``, ...) in the private folder (each optional)
    and returns the accounts that have an incoming folder.

    Returns:
        Mappings with the folder resolved inside the private path; empty if no file exists.

    Raises:
        ValueError: If a file is invalid or a folder escapes the private path.
    """
    mappings: list[BankAccountMapping] = []
    for config_file in bank_config_files(private_path):
        for account in load_bank_config(config_file):
            if not account.incoming_folder:
                continue
            incoming = (private_path / account.incoming_folder).resolve()
            if private_path not in incoming.parents:
                raise ValueError(f"'{config_file}': incomingFolder '{account.incoming_folder}' must be inside the private path.")
            mappings.append(BankAccountMapping(account.description, incoming, account.file_format))
    return mappings


def load_environment(name: str) -> EnvironmentSettings:
    """
    Resolves an environment name to its settings.

    Args:
        name: Environment name (lowercase letters, digits, underscores).

    Returns:
        EnvironmentSettings. The password is empty if it is unset or the CHANGE_ME placeholder.

    Raises:
        ValueError: If the environment, its private folder, its connection file or its
            default-data\bank-accounts.json is invalid.

    Example:
        >>> settings = load_environment("sample_environment")
    """
    if not _NAME_PATTERN.match(name):
        raise ValueError(f"Invalid environment name '{name}'.")

    config_path = _find_environment_file(name)
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if not config.get("privatePath"):
        raise ValueError(f"Environment file '{config_path}' must define 'privatePath'.")
    if "bankAccounts" in config:
        raise ValueError(
            f"'bankAccounts' in '{config_path}' is no longer supported. Move each account's "
            f"'incomingFolder' and 'format' into default-data\\{CONFIG_FILE_NAME} in the private folder; see environments/README.md."
        )
    private_path = Path(os.path.expandvars(str(config["privatePath"]))).expanduser().resolve()

    connection_file = private_path / "connection_strings.py"
    if not connection_file.is_file():
        raise ValueError(f"Missing '{connection_file}'. Run init-environment.ps1 -Environment {name}.")

    values = _read_python_assignments(connection_file)
    if not values.get("s_databasename"):
        raise ValueError(f"'{connection_file}' must define s_databasename.")

    password = str(values.get("s_password") or "")
    return EnvironmentSettings(
        name=name,
        database=str(values["s_databasename"]),
        username=str(values.get("s_username") or "postgres"),
        password="" if password == _PLACEHOLDER_PASSWORD else password,
        host=str(values.get("s_host") or "localhost"),
        port=int(values.get("n_port") or 5432),
        private_path=private_path,
        bank_accounts=_load_bank_accounts(private_path),
    )


def ensure_password(settings: EnvironmentSettings) -> None:
    """Fills in the database password from the PGPASSWORD variable (set by deploy.ps1), else prompts for it."""
    if not settings.password:
        settings.password = os.environ.get("PGPASSWORD") or getpass.getpass(f"Password for user {settings.username}: ")


def open_connection(settings: EnvironmentSettings) -> "psycopg2.extensions.connection":
    """
    Opens a database connection for an environment.

    The password comes from connection_strings.py, then the PGPASSWORD variable, then a prompt.

    Args:
        settings: The environment from load_environment.

    Returns:
        An open psycopg2 connection; the caller closes it.

    Raises:
        psycopg2.Error: If the connection fails.

    Example:
        >>> connection = open_connection(load_environment("sample_environment"))
    """
    ensure_password(settings)
    return psycopg2.connect(database=settings.database, user=settings.username, password=settings.password,
                            host=settings.host, port=settings.port)
