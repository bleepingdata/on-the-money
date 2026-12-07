"""Importing bank files into the database."""
import psycopg2


def duplicate_import_error(exc: psycopg2.errors.UniqueViolation) -> ValueError:
    """
    Turns the database's refusal to import duplicate transactions into a readable error.

    Args:
        exc: The error raised by bank.remove_duplicate_bank_transactions.

    Returns:
        A ValueError carrying the database's message and its hint on how to overwrite.
    """
    return ValueError(" ".join(part for part in (exc.diag.message_primary, exc.diag.message_hint) if part))


def post_import(cursor, import_identifier: int) -> None:
    """
    Runs the steps every import shares once its transactions are in bank.transaction: apply the import
    rules, post the general ledger entries and refresh the monthly summary.

    Args:
        cursor: A cursor in the importing transaction; the caller commits.
        import_identifier: The identifier returned by the bank.insert_bank_transaction_from_* function.

    Raises:
        psycopg2.Error: If a step fails; the caller rolls back.

    Example:
        >>> post_import(cursor, import_identifier)
    """
    cursor.execute("select bank.process_import_rules_from_bank_import (%s::int4)", (import_identifier,))
    cursor.execute("select books.insert_gl_from_bank_import (%s::int8)", (import_identifier,))
    cursor.execute("select fact_tbl.populate_account_summary_by_month()")
