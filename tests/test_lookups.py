"""Verify the lookup-table administration logic against a mocked database connection."""

import unittest
from unittest import mock

import psycopg2.errors

from otm.web import lookups

GL_TYPES = lookups.LOOKUP_TABLES['gl-types']


class LookupTests(unittest.TestCase):
    """Check validation, the built-in row protection and the mapping of database conflicts.

    Example:
        >>> # python -m unittest discover -s tests -p test_lookups.py
    """

    def setUp(self) -> None:
        """Create a connection whose cursor reports one affected row by default."""
        self.conn = mock.MagicMock()
        self.cursor = self.conn.cursor.return_value
        self.cursor.rowcount = 1

    def test_every_lookup_names_distinct_tables(self) -> None:
        """Each slug maps to its own table, so a request can never reach the wrong one."""
        tables = {(item.schema, item.table) for item in lookups.LOOKUP_TABLES.values()}
        self.assertEqual(len(tables), len(lookups.LOOKUP_TABLES))
        self.assertTrue(all(slug == item.slug for slug, item in lookups.LOOKUP_TABLES.items()))

    def test_validate_body_trims_and_limits_by_table(self) -> None:
        """Import rule descriptions may be long; every other description is limited to 50 characters."""
        self.assertEqual(lookups.validate_body({'name': ' a ', 'description': ' B '}, GL_TYPES), ('a', 'B'))
        long_text = {'name': 'a', 'description': 'x' * 2000}
        lookups.validate_body(long_text, lookups.LOOKUP_TABLES['import-rule-types'])
        with self.assertRaises(ValueError):
            lookups.validate_body(long_text, GL_TYPES)

    def test_built_in_rows_cannot_be_deleted_or_renamed(self) -> None:
        """Stored functions refer to built-in ids and names, so only the description may change."""
        with self.assertRaises(lookups.LookupConflictError):
            lookups.delete_row(self.conn, GL_TYPES, 1)
        self.cursor.fetchone.return_value = ('journal-entry',)
        with self.assertRaises(lookups.LookupConflictError):
            lookups.update_row(self.conn, GL_TYPES, 1, 'renamed', 'Journal Entry')
        self.conn.rollback.assert_called()

        lookups.update_row(self.conn, GL_TYPES, 1, 'journal-entry', 'A new description')
        self.conn.commit.assert_called_once()

    def test_database_conflicts_become_lookup_errors(self) -> None:
        """A duplicate name and a row still in use are reported as conflicts, not server errors."""
        self.cursor.execute.side_effect = psycopg2.errors.UniqueViolation()
        with self.assertRaises(lookups.LookupConflictError):
            lookups.add_row(self.conn, GL_TYPES, 'a', 'A')
        self.cursor.execute.side_effect = psycopg2.errors.ForeignKeyViolation()
        with self.assertRaises(lookups.LookupConflictError):
            lookups.delete_row(self.conn, GL_TYPES, 4)

    def test_missing_rows_are_reported(self) -> None:
        """Updating or deleting an id that does not exist is a not-found, and nothing is committed."""
        self.cursor.rowcount = 0
        with self.assertRaises(lookups.LookupNotFoundError):
            lookups.update_row(self.conn, GL_TYPES, 99, 'a', 'A')
        with self.assertRaises(lookups.LookupNotFoundError):
            lookups.delete_row(self.conn, GL_TYPES, 99)
        self.conn.commit.assert_not_called()


if __name__ == '__main__':
    unittest.main()
