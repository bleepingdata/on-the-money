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
