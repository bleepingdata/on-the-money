"""
Module: otm.cli
Purpose: The single command-line entry point, ``python -m otm <command>``.

Commands:
    import                 import one bank file into one existing bank account (--overwrite replaces duplicates)
    import-history         list the bank files recorded by earlier imports
    void-import            undo an import made by mistake (deletes its transactions and ledger entries)
    apply-config           insert the missing rows of an environment's start-up data (accounts-setup): types,
                           chart of accounts, system accounts, bank accounts, dates and import rules
    export-config          export the database's configuration to a new zip file (for another environment)
    serve                  run the web application on loopback

``-e/--environment`` names an environment defined under environments/ (see environments/README.md).
"""
import logging
import socket
import sys
from argparse import ArgumentParser, Namespace
from datetime import date
from pathlib import Path
from typing import Optional, Sequence

import psycopg2

from otm.config.config_set import SETUP_FOLDER, apply_config_set, load_config_set
from otm.config.environment import ensure_password, load_environment, open_connection
from otm.config.export import build_zip, export_configuration, write_zip

logger = logging.getLogger(__name__)

SERVE_HOST = "127.0.0.1"
SERVE_PORT = 5000  # Flask's default, which app.main uses


def _run_import(args: Namespace) -> int:
    """
    Imports one bank file into one existing bank account. To import several files, run it once per file.

    The file is read from the given location and left where it is. The format (OFX/QFX, ANZ Excel account or
    mortgage) is worked out from the file. With ``--preview`` the whole import is done and then rolled back, so
    nothing changes and the output shows what a real import would do.

    Args:
        args: Parsed arguments with environment, account (a bank account description), file, overwrite and preview.

    Returns:
        0 on success, 1 if the file could not be imported. Invalid arguments exit through the argument parser.

    Raises:
        None

    Example:
        >>> # python -m otm import -e sample_environment -a "Tractor Bank Current Account" -f statement.ofx --preview
    """
    from otm.importing.bank_file import BankAccountNotFoundError, find_bank_account, import_bank_file

    parser = args.parser
    try:
        settings = load_environment(args.environment)
    except ValueError as exc:
        parser.error(str(exc))

    file_path = Path(args.file).expanduser()
    if not file_path.is_file():
        parser.error(f"Unable to find file '{args.file}'")

    ensure_password(settings)
    connection = None
    try:
        data = file_path.read_bytes()
        connection = open_connection(settings)
        bank_account_id, description = find_bank_account(connection, args.account)
        logger.info("%s %s into '%s'", "Previewing" if args.preview else "Importing", file_path.name, description)
        result = import_bank_file(connection, file_path.name, data, bank_account_id, overwrite=args.overwrite,
                                  commit=not args.preview)
        if args.preview:
            connection.rollback()
    except (BankAccountNotFoundError, ValueError, OSError, psycopg2.Error) as exc:
        logger.error("FAILED %s: %s", file_path.name, str(exc).strip())
        return 1
    finally:
        if connection:
            connection.close()

    for earlier in result.same_file_imports:
        logger.warning("This exact file was already imported into '%s' on %s as %s (import %d).",
                       earlier["bank_account"], earlier["imported_at"].replace("T", " "), earlier["file_name"],
                       earlier["import_file_id"])
    if result.file_account_id:
        logger.info("Account id in the file: %s; the bank account's external identifier: %s",
                    result.file_account_id, result.account_external_id or "(none)")
    for label, lines in (("oldest", result.first_lines), ("newest", result.last_lines)):
        for line in lines:
            logger.info("  %s: %s %s %s", label, line["date"], line["amount"], line["description"])
    logger.info("%s %d transaction(s) from %s to %s%s", "Would import" if args.preview else "Imported",
                result.transaction_count, result.first_date, result.last_date,
                "" if args.preview else f" (import {result.import_file_id})")
    return 0


def _run_void_import(args: Namespace) -> int:
    """
    Undoes an import made by mistake: deletes its transactions and ledger entries and marks its record voided.

    Args:
        args: Parsed arguments with environment, import_id (from import-history), reason and preview.

    Returns:
        0 on success, 1 if the import does not exist, is already voided or the database cannot be changed.

    Raises:
        None

    Example:
        >>> # python -m otm void-import -e sample_environment --id 12 --reason "Wrong account"
    """
    from otm.importing.bank_file import ImportRecordNotFoundError, void_import

    try:
        settings = load_environment(args.environment)
    except ValueError as exc:
        args.parser.error(str(exc))

    ensure_password(settings)
    connection = None
    try:
        connection = open_connection(settings)
        effect = void_import(connection, args.import_id, args.reason, dry_run=args.preview)
    except (ImportRecordNotFoundError, ValueError, psycopg2.Error) as exc:
        logger.error("FAILED: %s", str(exc).strip())
        return 1
    finally:
        if connection:
            connection.close()

    logger.info("%s %d transaction(s), %d ledger row(s), %d split(s), %d transaction(s) linked by hand and %d "
                "transfer link(s)", "Would delete" if args.preview else "Voided import and deleted",
                effect["transactions"], effect["gl_rows"], effect["splits"], effect["manual_links"],
                effect["transfer_links"])
    return 0


def _run_import_history(args: Namespace) -> int:
    """
    Lists the files recorded by earlier imports, newest first, optionally for one bank account.

    Args:
        args: Parsed arguments with environment, account (a bank account description, or None for all) and limit.

    Returns:
        0 on success, 1 if the account does not exist or the database cannot be read.

    Raises:
        None

    Example:
        >>> # python -m otm import-history -e sample_environment -a "Tractor Card" -n 10
    """
    from otm.importing.bank_file import BankAccountNotFoundError, find_bank_account, list_imports

    try:
        settings = load_environment(args.environment)
    except ValueError as exc:
        args.parser.error(str(exc))
    if args.limit < 1:
        args.parser.error("--limit must be at least 1")

    ensure_password(settings)
    connection = None
    try:
        connection = open_connection(settings)
        bank_account_id = find_bank_account(connection, args.account)[0] if args.account else None
        imports = list_imports(connection, bank_account_id, args.limit)
    except (BankAccountNotFoundError, psycopg2.Error) as exc:
        logger.error("FAILED: %s", str(exc).strip())
        return 1
    finally:
        if connection:
            connection.close()

    for item in imports:
        logger.info("%d  %s  %s  %s  %d transaction(s) %s to %s%s  %s%s", item["import_file_id"],
                    item["imported_at"].replace("T", " "), item["bank_account"], item["file_name"],
                    item["transaction_count"], item["first_date"], item["last_date"],
                    "  (replaced duplicates)" if item["was_overwrite"] else "", item["file_sha256"][:12],
                    f"  VOIDED {item['voided_at'].replace('T', ' ')}: {item['void_reason']}" if item["voided_at"] else "")
    logger.info("%d import(s)", len(imports))
    return 0


def _run_apply_config(args: Namespace) -> int:
    """
    Applies (or validates) the environment's start-up data: the JSON files in its private ``accounts-setup``
    folder (put there by init-environment.ps1 from the chosen configuration set).

    Args:
        args: Parsed arguments with environment and validate_only.

    Returns:
        0 on success, 1 if the files are missing or invalid or the insert failed.

    Raises:
        None

    Example:
        >>> # python -m otm apply-config -e sample_environment --validate-only
    """
    try:
        settings = load_environment(args.environment)
    except ValueError as exc:
        args.parser.error(str(exc))

    folder = settings.private_path / SETUP_FOLDER
    try:
        data = load_config_set(folder)
    except FileNotFoundError as exc:
        logger.error("%s. Run .\\init-environment.ps1 -Environment %s [-ConfigSet <name>] to copy the missing files from the template.",
                     exc, args.environment)
        return 1
    except ValueError as exc:
        logger.error("%s", exc)
        return 1
    logger.info("Read start-up data from %s", folder)
    if args.validate_only:
        logger.info("Valid.")
        return 0

    connection = None
    try:
        connection = open_connection(settings)
        apply_config_set(connection, data)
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
        connection = open_connection(settings)
        cursor = connection.cursor()
        documents, skipped = export_configuration(cursor)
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



def _is_port_in_use(host: str, port: int) -> bool:
    """
    Tells whether a server already accepts connections on a port.

    A connect is used rather than a bind because on Windows a second server can bind a port that
    is already in use.

    Args:
        host: Address to check.
        port: TCP port to check.

    Returns:
        True if something accepted the connection, otherwise False.

    Raises:
        None

    Example:
        >>> _is_port_in_use("127.0.0.1", 5000)
        False
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        return probe.connect_ex((host, port)) == 0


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
    if _is_port_in_use(SERVE_HOST, SERVE_PORT):
        logger.error(
            "FAILED: something is already listening on %s:%d (another 'python -m otm serve' in a different "
            "terminal?). Stop it first, otherwise requests may go to the old server.", SERVE_HOST, SERVE_PORT
        )
        return 1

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
        >>> build_parser().parse_args(["import", "-e", "sample_environment", "-a", "Savings", "-f", "s.ofx"]).command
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

    import_parser = add_command("import", _run_import,
                                "Import one bank file (OFX, QFX or ANZ Excel) into one existing bank account. "
                                "Run it once per file.")
    import_parser.add_argument("-a", "--account", required=True, help="description of an existing bank account")
    import_parser.add_argument("-f", "--file", required=True, help="path of the bank file to import")
    import_parser.add_argument("--overwrite", action="store_true",
                               help="replace transactions (and their ledger entries, links and splits) that a file "
                                    "duplicates; without it such a file is not imported")
    import_parser.add_argument("--preview", action="store_true",
                               help="do the whole import, show what it would do, and change nothing")

    history_parser = add_command("import-history", _run_import_history,
                                 "List the bank files recorded by earlier imports, newest first.")
    history_parser.add_argument("-a", "--account", help="only this bank account (description); default all")
    history_parser.add_argument("-n", "--limit", type=int, default=50, help="most imports to list (default 50)")

    void_parser = add_command("void-import", _run_void_import,
                              "Undo an import made by mistake: delete its transactions and ledger entries and mark "
                              "it voided (the record and the file stay). Find the id with import-history.")
    void_parser.add_argument("--id", dest="import_id", type=int, required=True, help="import id from import-history")
    void_parser.add_argument("--reason", required=True, help="why the import is voided")
    void_parser.add_argument("--preview", action="store_true", help="show what would be deleted and change nothing")

    config_parser = add_command("apply-config", _run_apply_config,
                                "Insert the missing rows of the environment's start-up data from its private "
                                "accounts-setup folder.")
    config_parser.add_argument("--validate-only", action="store_true",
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
        >>> main(["apply-config", "-e", "sample_environment", "--validate-only"])
        0
    """
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
