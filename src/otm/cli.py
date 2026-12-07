"""
Module: otm.cli
Purpose: The single command-line entry point, ``python -m otm <command>``.

Commands:
    import                 import new bank files for an environment (--overwrite replaces duplicates)
    apply-default-data     insert an environment's missing default data: types, chart of accounts, system accounts,
                           bank accounts, dates and import rules
    apply-test-data        insert an environment's missing test data (sample bank accounts, chart accounts and
                           rules) on top of the default data
    export-config          export the database's configuration to a new zip file (for another environment)
    serve                  run the web application on loopback

``-e/--environment`` names an environment defined under environments/ (see environments/README.md).
"""
import logging
import sys
from argparse import ArgumentParser, Namespace
from datetime import date
from pathlib import Path
from typing import Optional, Sequence

import psycopg2

from otm.config.bank_config import load_bank_config
from otm.config.default_data import (DEFAULT_DATA_FOLDER, TEST_DATA_FOLDER, apply_default_data, apply_test_data,
                                     bank_config_files, load_default_data, load_test_data)
from otm.config.environment import ensure_password, load_environment, open_connection
from otm.config.export import build_zip, export_configuration, write_zip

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
        parser.error("No bank accounts with an 'incomingFolder' are configured in default-data\\bank-accounts.json or test-data\\bank-accounts.json. See environments/README.md.")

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
            import_file(settings, file_path, account, overwrite=args.overwrite)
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
                    import_file(settings, file_path, account, overwrite=args.overwrite)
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


def _run_apply_test_data(args: Namespace) -> int:
    """
    Applies (or validates) the environment's test-data JSON files: sample bank accounts, chart accounts and rules
    on top of the default data, which must already be applied.

    Args:
        args: Parsed arguments with environment and validate_only.

    Returns:
        0 on success, 1 if the files are missing or invalid or the insert failed.

    Raises:
        None

    Example:
        >>> # python -m otm apply-test-data -e sample_environment --validate-only
    """
    try:
        settings = load_environment(args.environment)
    except ValueError as exc:
        args.parser.error(str(exc))

    folder = settings.private_path / TEST_DATA_FOLDER
    try:
        data = load_test_data(folder)
    except FileNotFoundError as exc:
        logger.error("%s. Run .\\init-environment.ps1 -Environment %s -TestData to copy the template's test data.",
                     exc, args.environment)
        return 1
    except ValueError as exc:
        logger.error("%s", exc)
        return 1
    logger.info("Read test data from %s", folder)
    if args.validate_only:
        logger.info("Valid.")
        return 0

    connection = None
    try:
        connection = open_connection(settings)
        apply_test_data(connection, data)
    except (psycopg2.Error, ValueError) as exc:
        logger.error("FAILED: %s", str(exc).strip())
        return 1
    finally:
        if connection:
            connection.close()

    logger.info("Done")
    return 0


def _run_export_config(args: Namespace) -> int:
    """
    Exports the environment's configuration to a new zip file, ready to unzip into another environment.

    Args:
        args: Parsed arguments with environment and output (None: ``<environment>-config-<date>.zip`` in the
            current folder).

    Returns:
        0 on success, 1 if the database cannot be read, the exported data is not valid or the file exists.

    Raises:
        None

    Example:
        >>> # python -m otm export-config -e sample_environment -o C:\\temp\\sample.zip
    """
    try:
        settings = load_environment(args.environment)
    except ValueError as exc:
        args.parser.error(str(exc))

    path = Path(args.output or f"{args.environment}-config-{date.today():%Y%m%d}.zip")
    if path.exists():
        logger.error("FAILED: %s already exists; it is never overwritten. Choose another file with -o.", path)
        return 1

    connection = None
    cursor = None
    try:
        # incomingFolder and format are not in the database, so they are carried over from the current file
        bank_accounts = [account for path in bank_config_files(settings.private_path)
                         for account in load_bank_config(path)]
        existing = bank_accounts or None
        connection = open_connection(settings)
        cursor = connection.cursor()
        documents, skipped = export_configuration(cursor, existing)
        write_zip(path, build_zip(documents))
    except (psycopg2.Error, OSError, ValueError) as exc:
        logger.error("FAILED: %s", str(exc).strip())
        return 1
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()

    for message in skipped:
        logger.warning("Not exported: %s", message)
    logger.info("Wrote %s (%d files). It holds private information: keep it private.", path, len(documents))
    return 0



def _run_serve(args: Namespace) -> int:
    """
    Runs the web application. It is imported here because importing it connects to the database.

    Args:
        args: Parsed arguments (none used).

    Returns:
        0 when the server stops; 1 if the API is not set up (missing connection_strings.py or
        OTM_API_* variables), after logging how to fix it.

    Raises:
        ModuleNotFoundError: If a module other than connection_strings is missing.

    Example:
        >>> # python -m otm serve
    """
    try:
        from otm.web.app import main as serve
    except ModuleNotFoundError as exc:
        if exc.name != "connection_strings":
            raise
        logger.error(
            "FAILED: connection_strings.py was not found. It holds the database connection details and is "
            "copied next to the otm package by deploy.ps1. Run .\\init-environment.ps1 -Environment <name> "
            "once, set the password, then .\\deploy.ps1 -Environment <name> -Target Python and run "
            "'python -m otm serve' from the deployed folder (default C:\\otm\\src). See the README "
            "section 'Which environment the API uses'."
        )
        return 1
    except RuntimeError as exc:
        logger.error("FAILED: %s", exc)
        return 1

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
    import_parser.add_argument("--overwrite", action="store_true",
                               help="replace transactions (and their ledger entries, links and splits) that a file "
                                    "duplicates; without it such a file is not imported")

    default_parser = add_command("apply-default-data", _run_apply_default_data,
                                 "Insert the environment's default data from its private default-data folder.")
    default_parser.add_argument("--validate-only", action="store_true",
                                help="validate the files without touching the database")

    test_parser = add_command("apply-test-data", _run_apply_test_data,
                              "Insert the environment's test data (sample bank accounts, chart accounts and rules) "
                              "from its private test-data folder. Apply the default data first.")
    test_parser.add_argument("--validate-only", action="store_true",
                             help="validate the files without touching the database")

    export_parser = add_command("export-config", _run_export_config,
                                "Export the environment's configuration (types, chart of accounts, bank accounts and "
                                "rules) to a new zip file, for setting up another environment.")
    export_parser.add_argument("-o", "--output", help="zip file to create (default: <environment>-config-<date>.zip "
                                                      "in the current folder); an existing file is never overwritten")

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
