"""
Module: otm.web.lookups
Purpose: Views and administers the lookup tables (types) that the rest of the database refers to.

Every lookup table has an id, a name and a description. This module describes each table once
(LOOKUP_TABLES) and implements list, add, update and delete for all of them, so the web routes and
pages are the same for every table. The built-in rows (those in the shipped default data) are
protected: stored functions and the import code refer to their ids and names, so they cannot be
deleted and their names cannot change; their descriptions can.
"""
import logging
from dataclasses import dataclass
from typing import Any, Optional

import psycopg2
import psycopg2.errors
from psycopg2 import sql

logger = logging.getLogger(__name__)

MAX_NAME_LENGTH = 50
_DEFAULT_DESCRIPTION_LENGTH = 50


@dataclass(frozen=True)
class LookupTable:
    """Describes one lookup table and the table that refers to it."""
    slug: str
    title: str
    schema: str
    table: str
    id_column: str
    name_column: str
    usage_schema: str
    usage_table: str
    usage_column: str
    protected_ids: tuple[int, ...]
    description_max_length: int = _DEFAULT_DESCRIPTION_LENGTH


LOOKUP_TABLES: dict[str, LookupTable] = {table.slug: table for table in (
    LookupTable("gl-types", "GL types", "books", "gl_type", "gl_type_id", "gl_type",
                "books", "general_ledger", "gl_type_id", (1, 2, 3)),
    LookupTable("ledger-account-types", "Ledger account types", "books", "account_type", "account_type_id",
                "account_type", "books", "account", "account_type_id", (0, 1, 2, 3, 4, 5)),
    LookupTable("bank-account-types", "Bank account types", "bank", "account_type", "bank_account_type_id",
                "bank_account_type", "bank", "account", "bank_account_type_id", (0, 1, 2, 3)),
    LookupTable("debt-types", "Debt types", "bank", "debt_type", "debt_type_id", "debt_type",
                "bank", "account_debt_type", "debt_type_id", (0, 1, 2)),
    LookupTable("import-rule-types", "Import rule types", "bank", "import_rule_type", "import_rule_type_id",
                "import_rule_type", "bank", "import_rule", "import_rule_type_id", tuple(range(10)),
                description_max_length=2000),
)}


class LookupNotFoundError(Exception):
    """The requested row does not exist."""


class LookupConflictError(Exception):
    """The change is refused: a duplicate, a built-in row, or a row that is in use."""


def validate_body(data: Any, lookup: LookupTable) -> tuple[str, str]:
    """
    Validates the JSON body of an add or update request.

    Args:
        data: The decoded request body.
        lookup: The table the request is for.

    Returns:
        The trimmed (name, description) pair.

    Raises:
        ValueError: If the body is not an object, or name or description is missing, blank or too long.

    Example:
        >>> validate_body({"name": "accrual", "description": "Accrual"}, LOOKUP_TABLES["gl-types"])
        ('accrual', 'Accrual')
    """
    if not isinstance(data, dict):
        raise ValueError('Request body must be a JSON object')
    values = []
    for key, maximum in (('name', MAX_NAME_LENGTH), ('description', lookup.description_max_length)):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'{key} is required')
        value = value.strip()
        if len(value) > maximum:
            raise ValueError(f'{key} must be at most {maximum} characters')
        values.append(value)
    return values[0], values[1]


def _table(lookup: LookupTable) -> sql.Identifier:
    """
    Builds the safely quoted schema-qualified name of a lookup table.

    Args:
        lookup: The table.

    Returns:
        The identifier for use in a composed query.

    Raises:
        None

    Example:
        >>> _table(LOOKUP_TABLES["gl-types"])
        Identifier('books', 'gl_type')
    """
    return sql.Identifier(lookup.schema, lookup.table)


def list_rows(conn: "psycopg2.extensions.connection", lookup: LookupTable) -> list[dict]:
    """
    Lists every row of a lookup table with the number of rows that use it.

    Args:
        conn: Open psycopg2 connection.
        lookup: The table to list.

    Returns:
        Dicts of id, name, description, usage_count and is_protected, ordered by id.

    Raises:
        psycopg2.DatabaseError: If the query fails.

    Example:
        >>> list_rows(conn, LOOKUP_TABLES["gl-types"])[0]["name"]
        'journal-entry'
    """
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(sql.SQL(
            "SELECT t.{id}, t.{name}, t.description, "
            "(SELECT COUNT(*) FROM {usage} AS u WHERE u.{usage_column} = t.{id}) "
            "FROM {table} AS t ORDER BY t.{id}"
        ).format(id=sql.Identifier(lookup.id_column), name=sql.Identifier(lookup.name_column),
                 usage=sql.Identifier(lookup.usage_schema, lookup.usage_table),
                 usage_column=sql.Identifier(lookup.usage_column), table=_table(lookup)))
        return [{'id': row[0], 'name': row[1], 'description': row[2], 'usage_count': row[3],
                 'is_protected': row[0] in lookup.protected_ids} for row in cur.fetchall()]
    except psycopg2.DatabaseError:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def add_row(conn: "psycopg2.extensions.connection", lookup: LookupTable, name: str, description: str) -> int:
    """
    Adds a row with the next free id (one more than the highest existing id).

    Args:
        conn: Open psycopg2 connection.
        lookup: The table to add to.
        name: The new row's name.
        description: The new row's description.

    Returns:
        The new row's id.

    Raises:
        LookupConflictError: If the name or description already exists.
        psycopg2.DatabaseError: If the insert fails.

    Example:
        >>> add_row(conn, LOOKUP_TABLES["gl-types"], "accrual", "Accrual")
        4
    """
    cur = None
    try:
        cur = conn.cursor()
        # Default data inserts explicit ids, so the identity sequence cannot be relied on
        cur.execute(sql.SQL(
            "INSERT INTO {table} ({id}, {name}, description) "
            "SELECT COALESCE(MAX({id}), 0) + 1, %s::varchar, %s::varchar FROM {table} RETURNING {id}"
        ).format(table=_table(lookup), id=sql.Identifier(lookup.id_column),
                 name=sql.Identifier(lookup.name_column)), (name, description))
        row_id = cur.fetchone()[0]
        conn.commit()
        return row_id
    except psycopg2.errors.UniqueViolation as exc:
        conn.rollback()
        raise LookupConflictError('A row with that name or description already exists') from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def update_row(conn: "psycopg2.extensions.connection", lookup: LookupTable, row_id: int,
               name: str, description: str) -> None:
    """
    Changes a row's name and description. The name of a built-in row cannot change.

    Args:
        conn: Open psycopg2 connection.
        lookup: The table to update.
        row_id: Id of the row.
        name: The new name.
        description: The new description.

    Returns:
        None

    Raises:
        LookupNotFoundError: If the row does not exist.
        LookupConflictError: If the name or description already exists, or a built-in row's name would change.
        psycopg2.DatabaseError: If the update fails.

    Example:
        >>> update_row(conn, LOOKUP_TABLES["gl-types"], 4, "accrual", "Accrual entry")
    """
    cur = None
    try:
        cur = conn.cursor()
        if row_id in lookup.protected_ids:
            cur.execute(sql.SQL("SELECT {name} FROM {table} WHERE {id} = %s::smallint").format(
                name=sql.Identifier(lookup.name_column), table=_table(lookup),
                id=sql.Identifier(lookup.id_column)), (row_id,))
            current = cur.fetchone()
            if current is not None and current[0] != name:
                raise LookupConflictError(f"The name of built-in row {row_id} cannot be changed")
        cur.execute(sql.SQL(
            "UPDATE {table} SET {name} = %s::varchar, description = %s::varchar WHERE {id} = %s::smallint"
        ).format(table=_table(lookup), name=sql.Identifier(lookup.name_column),
                 id=sql.Identifier(lookup.id_column)), (name, description, row_id))
        if cur.rowcount == 0:
            raise LookupNotFoundError(f'{lookup.title} row {row_id} not found')
        conn.commit()
    except psycopg2.errors.UniqueViolation as exc:
        conn.rollback()
        raise LookupConflictError('A row with that name or description already exists') from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def delete_row(conn: "psycopg2.extensions.connection", lookup: LookupTable, row_id: int) -> None:
    """
    Deletes a row that nothing uses. Built-in rows cannot be deleted.

    Args:
        conn: Open psycopg2 connection.
        lookup: The table to delete from.
        row_id: Id of the row.

    Returns:
        None

    Raises:
        LookupNotFoundError: If the row does not exist.
        LookupConflictError: If the row is built in or still used.
        psycopg2.DatabaseError: If the delete fails.

    Example:
        >>> delete_row(conn, LOOKUP_TABLES["gl-types"], 4)
    """
    if row_id in lookup.protected_ids:
        raise LookupConflictError(f'Row {row_id} is built in and cannot be deleted')
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(sql.SQL("DELETE FROM {table} WHERE {id} = %s::smallint").format(
            table=_table(lookup), id=sql.Identifier(lookup.id_column)), (row_id,))
        if cur.rowcount == 0:
            raise LookupNotFoundError(f'{lookup.title} row {row_id} not found')
        conn.commit()
    except psycopg2.errors.ForeignKeyViolation as exc:
        conn.rollback()
        raise LookupConflictError(f'Row {row_id} is in use and cannot be deleted') from exc
    except Exception:
        conn.rollback()
        raise
    finally:
        if cur:
            cur.close()


def find(slug: str) -> Optional[LookupTable]:
    """
    Finds a lookup table by its URL slug.

    Args:
        slug: The slug, e.g. ``gl-types``.

    Returns:
        The table, or None for an unknown slug.

    Raises:
        None

    Example:
        >>> find("debt-types").table
        'debt_type'
    """
    return LOOKUP_TABLES.get(slug)
