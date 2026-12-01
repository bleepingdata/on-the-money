"""Verify the bank transaction split logic against a mocked database connection."""

import unittest
from decimal import Decimal
from unittest import mock

from otm.web import bank_transactions


def split_body(**overrides) -> dict:
    """A valid split body: 800.00 to account 21 and 2,200.00 to account 54."""
    body = {'lines': [{'account_id': 21, 'amount': 800}, {'account_id': 54, 'amount': 2200}]}
    body.update(overrides)
    return body


class BankTransactionSplitTests(unittest.TestCase):
    """Check validation and the stored function call.

    Example:
        >>> # python -m unittest discover -s tests -p test_bank_transactions.py
    """

    def setUp(self) -> None:
        """Create a connection with a mock cursor."""
        self.conn = mock.MagicMock()
        self.cursor = self.conn.cursor.return_value

    def test_invalid_bodies_are_rejected_before_the_database(self) -> None:
        """Bad input must never reach a query."""
        line = {'account_id': 21, 'amount': 800}
        cases = {
            'not an object': [],
            'no lines': {},
            'one line': {'lines': [line]},
            'three lines': {'lines': [line, line, line]},
            'line not an object': {'lines': [line, 5]},
            'bool account': {'lines': [line, {'account_id': True, 'amount': 5}]},
            'zero account': {'lines': [line, {'account_id': 0, 'amount': 5}]},
            'zero amount': {'lines': [line, {'account_id': 54, 'amount': 0}]},
            'negative amount': {'lines': [line, {'account_id': 54, 'amount': -5}]},
            'three decimals': {'lines': [line, {'account_id': 54, 'amount': 1.005}]},
            'same account twice': {'lines': [line, {'account_id': 21, 'amount': 5}]},
        }
        for name, body in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                bank_transactions.set_split(self.conn, 1, body)
        self.conn.cursor.assert_not_called()

    def test_valid_split_is_parsed_in_order(self) -> None:
        """The amounts keep their exact decimal value."""
        self.assertEqual(bank_transactions.parse_split(split_body()), [(21, Decimal('800')), (54, Decimal('2200'))])

    def test_split_calls_the_stored_function_and_commits(self) -> None:
        """The transaction id, both accounts and both amounts are passed, with casts."""
        bank_transactions.set_split(self.conn, 12345, split_body())
        statement, params = self.cursor.execute.call_args.args
        self.assertIn('books.set_bank_transaction_split', statement)
        self.assertEqual(params, (12345, 21, Decimal('800'), 54, Decimal('2200')))
        self.conn.commit.assert_called_once()

    def test_failed_split_rolls_back(self) -> None:
        """A database failure must not leave the shared connection mid-transaction."""
        self.cursor.execute.side_effect = RuntimeError('boom')
        with self.assertRaises(RuntimeError):
            bank_transactions.set_split(self.conn, 1, split_body())
        self.conn.rollback.assert_called_once()
        self.conn.commit.assert_not_called()


if __name__ == '__main__':
    unittest.main()
