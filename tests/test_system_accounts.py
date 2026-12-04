"""Verify the system account logic against a mocked database connection."""

import types
import unittest
from unittest import mock

import psycopg2.errors

from otm.web import system_accounts


class FakeWrongAccount(psycopg2.errors.InvalidParameterValue):
    """The database's refusal of an account of the wrong kind, with the message and hint it raises."""
    diag = types.SimpleNamespace(message_primary='Account 7 is a liability account; the Cash in Transit account must be an asset',
                                 message_hint='Choose an asset account')


class FakeMissingAccount(psycopg2.errors.NoDataFound):
    """The database's report that the account does not exist."""
    diag = types.SimpleNamespace(message_primary='Account not found: 99', message_hint=None)


class SystemAccountTests(unittest.TestCase):
    """Check request validation, the stored function calls and the error mapping.

    Example:
        >>> # python -m unittest discover -s tests -p test_system_accounts.py
    """

    def setUp(self) -> None:
        """Create a connection with a mock cursor."""
        self.conn = mock.MagicMock()
        self.cursor = self.conn.cursor.return_value

    def test_invalid_requests_are_rejected_before_the_database(self) -> None:
        """Bad input must never reach a query."""
        for name, body in {'not an object': [], 'missing': {}, 'text': {'account_id': '5'},
                           'bool': {'account_id': True}, 'zero': {'account_id': 0}}.items():
            with self.subTest(name), self.assertRaises(ValueError):
                system_accounts.set_system_account(self.conn, 'cash_in_transit', body)
        with self.assertRaises(system_accounts.SystemAccountNotFoundError):
            system_accounts.set_system_account(self.conn, 'no_such_role', {'account_id': 5})
        self.conn.cursor.assert_not_called()

    def test_choosing_an_account_calls_the_stored_function_and_commits(self) -> None:
        """The role and the account are passed with casts."""
        system_accounts.set_system_account(self.conn, 'cash_in_transit', {'account_id': 42})
        statement, params = self.cursor.execute.call_args.args
        self.assertIn('books.set_system_account', statement)
        self.assertEqual(params, ('cash_in_transit', 42))
        self.conn.commit.assert_called_once()

    def test_a_wrong_kind_of_account_becomes_a_value_error_with_its_hint(self) -> None:
        """The message says why the account was refused and what to choose instead."""
        self.cursor.execute.side_effect = FakeWrongAccount('x')
        with self.assertRaisesRegex(ValueError, 'must be an asset Choose an asset account'):
            system_accounts.set_system_account(self.conn, 'cash_in_transit', {'account_id': 7})
        self.conn.rollback.assert_called_once()

    def test_a_missing_account_becomes_not_found(self) -> None:
        """An account id that does not exist is a 404, not a 500."""
        self.cursor.execute.side_effect = FakeMissingAccount('x')
        with self.assertRaises(system_accounts.SystemAccountNotFoundError):
            system_accounts.set_system_account(self.conn, 'cash_in_transit', {'account_id': 99})

    def test_roles_are_listed_with_their_titles_and_chosen_account(self) -> None:
        """A role with no account chosen still appears, with empty account fields."""
        self.cursor.fetchall.return_value = [('cash_in_transit', None, None, None)]
        roles = system_accounts.list_system_accounts(self.conn)
        self.assertEqual(roles[0]['title'], 'Cash in Transit')
        self.assertEqual(roles[0]['account_type'], 'asset')
        self.assertIsNone(roles[0]['account_id'])


if __name__ == '__main__':
    unittest.main()
