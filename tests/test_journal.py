"""Verify the journal entry logic against a mocked database connection."""

import unittest
from datetime import date
from decimal import Decimal
from unittest import mock

from otm.web import journal


def entry_body(**overrides) -> dict:
    """A valid journal entry request body: Dr Shares 500, Cr Revaluation Surplus 500."""
    body = {'gl_date': '2024-06-30', 'memo': 'Revalue shares',
            'debits': [{'account_id': 21, 'amount': 500}], 'credits': [{'account_id': 30, 'amount': 500}]}
    body.update(overrides)
    return body


class JournalTests(unittest.TestCase):
    """Check validation, the stored function call and the grouping of listed entries.

    Example:
        >>> # python -m unittest discover -s tests -p test_journal.py
    """

    def setUp(self) -> None:
        """Create a connection with a mock cursor."""
        self.conn = mock.MagicMock()
        self.cursor = self.conn.cursor.return_value

    def test_invalid_bodies_are_rejected_before_the_database(self) -> None:
        """Bad input must never reach a query."""
        cases = {
            'not an object': [],
            'no date': entry_body(gl_date=None),
            'bad date': entry_body(gl_date='30/06/2024'),
            'no memo': entry_body(memo='  '),
            'long memo': entry_body(memo='x' * 257),
            'no debits': entry_body(debits=[]),
            'too many credits': entry_body(credits=[{'account_id': 30, 'amount': 100}] * 3),
            'line not an object': entry_body(debits=[500]),
            'bool account': entry_body(debits=[{'account_id': True, 'amount': 500}]),
            'zero account': entry_body(debits=[{'account_id': 0, 'amount': 500}]),
            'zero amount': entry_body(debits=[{'account_id': 21, 'amount': 0}], credits=[{'account_id': 30, 'amount': 0}]),
            'negative amount': entry_body(debits=[{'account_id': 21, 'amount': -5}], credits=[{'account_id': 30, 'amount': -5}]),
            'three decimals': entry_body(debits=[{'account_id': 21, 'amount': 1.005}], credits=[{'account_id': 30, 'amount': 1.005}]),
            'unbalanced': entry_body(credits=[{'account_id': 30, 'amount': 499.99}]),
        }
        for name, body in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                journal.add_journal_entry(self.conn, body)
        self.conn.cursor.assert_not_called()

    def test_split_lines_that_balance_are_accepted(self) -> None:
        """Two debits of 300 and 200 balance a single credit of 500."""
        entry = journal.parse_journal_entry(entry_body(
            debits=[{'account_id': 21, 'amount': 300}, {'account_id': 22, 'amount': '200.00'}]))
        self.assertEqual(entry['debits'], [(21, Decimal('300')), (22, Decimal('200.00'))])
        self.assertEqual(entry['gl_date'], date(2024, 6, 30))

    def test_add_posts_through_the_stored_function_and_commits(self) -> None:
        """Unused second lines are sent as NULL, and the new grouping id is returned."""
        self.cursor.fetchone.return_value = (42,)
        self.assertEqual(journal.add_journal_entry(self.conn, entry_body()), 42)
        statement, params = self.cursor.execute.call_args.args
        self.assertIn('books.insert_journal_entry_basic', statement)
        self.assertEqual(params, (date(2024, 6, 30), 'Revalue shares', 21, Decimal('500'), 30, Decimal('500'),
                                  None, None, None, None))
        self.conn.commit.assert_called_once()

    def test_failed_post_rolls_back(self) -> None:
        """A database failure must not leave the shared connection mid-transaction."""
        self.cursor.execute.side_effect = RuntimeError('boom')
        with self.assertRaises(RuntimeError):
            journal.add_journal_entry(self.conn, entry_body())
        self.conn.rollback.assert_called_once()
        self.conn.commit.assert_not_called()

    def test_list_groups_lines_into_entries(self) -> None:
        """Rows of one grouping id become one entry, in the order returned."""
        self.cursor.fetchall.return_value = [
            (7, date(2024, 6, 30), 'Revalue', 21, '15001', 'Shares', Decimal('500.00'), Decimal('0.00')),
            (7, date(2024, 6, 30), 'Revalue', 30, '30003', 'Revaluation Surplus', Decimal('0.00'), Decimal('500.00')),
            (6, date(2024, 6, 1), 'Earlier', 21, '15001', 'Shares', Decimal('10.00'), Decimal('0.00')),
        ]
        entries = journal.list_journal_entries(self.conn, 50, 0)
        self.assertEqual([entry['gl_grouping_id'] for entry in entries], [7, 6])
        self.assertEqual(entries[0]['gl_date'], '2024-06-30')
        self.assertEqual(len(entries[0]['lines']), 2)
        self.assertEqual(entries[0]['lines'][1]['credit_amount'], 500.0)

    def test_list_rejects_out_of_range_paging(self) -> None:
        """Paging is checked before the query."""
        for limit, offset in ((0, 0), (201, 0), (10, -1)):
            with self.subTest(limit=limit, offset=offset), self.assertRaises(ValueError):
                journal.list_journal_entries(self.conn, limit, offset)
        self.conn.cursor.assert_not_called()


if __name__ == '__main__':
    unittest.main()
