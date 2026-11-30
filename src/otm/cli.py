"""
Module: otm.cli
Purpose: The single command-line entry point, ``python -m otm <command>``.

Commands:
    import                 import new bank files for an environment
    apply-default-data     insert an environment's default data (account types, chart of accounts)
    apply-bank-accounts    create or update an environment's bank accounts from bank-accounts.json
    serve                  run the web application on loopback

``-e/--environment`` names an environment defined under environments/ (see environments/README.md).
"""
import logging
import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import Optional, Sequence

import psycopg2

from otm.config.bank_config import CONFIG_FILE_NAME, apply_bank_config, load_bank_config
from otm.config.default_data import DEFAULT_DATA_FOLDER, apply_default_data, load_default_data
from otm.config.environment import ensure_password, load_environment, open_connection

logger = logging.getLogger(__name__)


def _run_import(args: Namespace) -> int:
    """
    Imports new bank files, or one named file, for an environment.

    Args:
        args: Parsed arguments with environment, account and file.

    Returns:
        0 on success, 1 if any file failed. Invalid arguments exit through the argument parser.

    Raises:
        None

    Example:
        >>> # python -m otm import -e sample_environment -a "Tractor Bank Current Account"
    """
    from otm.importing.incoming import (archive_file, find_account_for_file, import_file, locate_file,
                                        pending_files)

    parser = args.parser
    try:
        settings = load_environment(args.environment)
    except ValueError as exc:
        parser.error(str(exc))

    accounts = settings.bank_accounts
    if args.account:
        accounts = [a for a in accounts if a.description.lower() == args.account.lower()]
        if not accounts:
            known = ", ".join(a.description for a in settings.bank_accounts) or "(none)"
            parser.error(f"Account '{args.account}' is not mapped in this environment. Mapped: {known}")
    if not accounts:
        parser.error("No bank accounts with an 'incomingFolder' are configured in bank-accounts.json. See environments/README.md.")

    ensure_password(settings)
    failures = 0

    if args.file:
        try:
            file_path = locate_file(settings, args.file)
        except FileNotFoundError as exc:
            parser.error(str(exc))
        account = accounts[0] if args.account else find_account_for_file(settings, file_path)
        if account is None:
            parser.error("Cannot tell which account this file is for; add -a \"<account>\".")
        try:
            logger.info("Importing %s into '%s'", file_path.name, account.description)
            import_file(settings, file_path, account)
            if file_path.resolve().parent == account.incoming_folder:
                archive_file(file_path, account)
        except Exception as exc:
            logger.error("FAILED %s: %s", file_path.name, exc)
            failures += 1
    else:
        for account in accounts:
            files = pending_files(account)
            logger.info("%s: %d file(s) waiting in %s", account.description, len(files), account.incoming_folder)
            for file_path in files:
                try:
                    logger.info("  Importing %s", file_path.name)
                    import_file(settings, file_path, account)
                    archive_file(file_path, account)
                except Exception as exc:
                    logger.error("  FAILED %s: %s", file_path.name, exc)
                    failures += 1
                    break  # later files for this account may depend on this one

    logger.info("Done%s", f" with {failures} failure(s)" if failures else "")
    return 1 if failures else 0


def _run_apply_default_data(args: Namespace) -> int:
    """
    Applies (or validates) the environment's default-data JSON files.

    Args:
        args: Parsed arguments with environment and validate_only.

    Returns:
        0 on success, 1 if the files are missing or invalid or the insert failed.

    Raises:
        None

    Example:
        >>> # python -m otm apply-default-data -e sample_environment --validate-only
    """
    try:
        settings = load_environment(args.environment)
    except ValueError as exc:
        args.parser.error(str(exc))

    folder = settings.private_path / DEFAULT_DATA_FOLDER
    try:
        data = load_default_data(folder)
    except FileNotFoundError as exc:
        logger.error("%s. Run .\\init-environment.ps1 -Environment %s to copy the missing files from the template.",
                     exc, args.environment)
        return 1
    except ValueError as exc:
        logger.error("%s", exc)
        return 1
    logger.info("Read default data from %s", folder)
    if args.validate_only:
        logger.info("Valid.")
        return 0

    connection = None
    try:
        connection = open_connection(settings)
        apply_default_data(connection, data)
    except (psycopg2.Error, ValueError) as exc:
        logger.error("FAILED: %s", str(exc).strip())
        return 1
    finally:
        if connection:
            connection.close()

    logger.info("Done")
    return 0


def _run_apply_bank_accounts(args: Namespace) -> int:
    """
    Applies (or validates) the environment's bank-accounts.json.

    Args:
        args: Parsed arguments with environment, config and validate_only.

    Returns:
        0 on success, 1 if the file is invalid or the database update failed.

    Raises:
        None

    Example:
        >>> # python -m otm apply-bank-accounts -e sample_environment
    """
    try:
        settings = load_environment(args.environment)
    except ValueError as exc:
        args.parser.error(str(exc))

    config_path = Path(args.config).expanduser() if args.config else settings.private_path / CONFIG_FILE_NAME
    try:
        accounts = load_bank_config(config_path)
    except (FileNotFoundError, ValueError) as exc:
        logger.error("%s", exc)
        return 1
    logger.info("Read %d bank account(s) from %s", len(accounts), config_path)
    if args.validate_only:
        logger.info("Valid.")
        return 0

    connection = None
    try:
        connection = open_connection(settings)
        apply_bank_config(connection, accounts)
    except psycopg2.Error as exc:
        logger.error("FAILED: %s", str(exc).strip())
        return 1
    finally:
        if connection:
            connection.close()

    logger.info("Done")
    return 0


def _run_serve(args: Namespace) -> int:
    """
    Runs the web application. It is imported here because importing it connects to the database.

    Args:
        args: Parsed arguments (none used).

    Returns:
        0 when the server stops.

    Raises:
        RuntimeError: If the OTM_API_PASSWORD or OTM_API_SECRET_KEY variables are not set.

    Example:
        >>> # python -m otm serve
    """
    from otm.web.app import main as serve

    serve()
    return 0


def build_parser() -> ArgumentParser:
    """
    Builds the argument parser with all commands.

    Args:
        None

    Returns:
        The configured parser; each command sets ``handler`` and ``parser`` defaults.

    Raises:
        None

    Example:
        >>> build_parser().parse_args(["import", "-e", "sample_environment"]).command
        'import'
    """
    parser = ArgumentParser(prog="otm", description="On The Money command-line interface.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="<command>")

    def add_command(name: str, handler, help_text: str, needs_environment: bool = True) -> ArgumentParser:
        sub = commands.add_parser(name, help=help_text, description=help_text)
        sub.set_defaults(handler=handler, parser=sub)
        if needs_environment:
            sub.add_argument("-e", "--environment", required=True, help="environment name")
        return sub

    import_parser = add_command("import", _run_import, "Import new bank files (OFX and ANZ Excel) for an environment.")
    import_parser.add_argument("-a", "--account", help="bank account description (limits the run to this account)")
    import_parser.add_argument("-f", "--file",
                               help="import this one file: a path, or a file name found under the incoming folders")

    default_parser = add_command("apply-default-data", _run_apply_default_data,
                                 "Insert the environment's default data from its private default-data folder.")
    default_parser.add_argument("--validate-only", action="store_true",
                                help="validate the files without touching the database")

    bank_parser = add_command("apply-bank-accounts", _run_apply_bank_accounts,
                              "Create or update the environment's bank accounts from its bank-accounts.json.")
    bank_parser.add_argument("-c", "--config", help=f"configuration file (default: <privatePath>\\{CONFIG_FILE_NAME})")
    bank_parser.add_argument("--validate-only", action="store_true",
                             help="validate the file without touching the database")

    add_command("serve", _run_serve, "Run the web application on 127.0.0.1.", needs_environment=False)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """
    Runs the command named on the command line.

    Args:
        argv: Arguments after the program name; defaults to sys.argv[1:].

    Returns:
        The process exit code.

    Raises:
        None

    Example:
        >>> main(["apply-default-data", "-e", "sample_environment", "--validate-only"])
        0
    """
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
