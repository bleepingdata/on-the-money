"""Verify the bank transaction split logic against a mocked database connection."""

import types
import unittest
from datetime import date
from decimal import Decimal
from unittest import mock

import psycopg2.errors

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


class BankTransactionSearchTests(unittest.TestCase):
    """Check search parameter validation and the stored function call.

    Example:
        >>> # python -m unittest discover -s tests -p test_bank_transactions.py
    """

    def setUp(self) -> None:
        """Create a connection with a mock cursor."""
        self.conn = mock.MagicMock()
        self.cursor = self.conn.cursor.return_value

    def test_invalid_searches_are_rejected_before_the_database(self) -> None:
        """Bad input must never reach a query."""
        cases = {
            'nothing to search for': {},
            'blank text only': {'q': '   '},
            'dates only': {'from': '2026-01-01'},
            'bank account only': {'bank_account_id': '1'},
            'text too long': {'q': 'x' * 256},
            'amount not a number': {'amount_min': 'abc'},
            'negative amount': {'amount_max': '-5'},
            'three decimals': {'amount_min': '1.005'},
            'amounts back to front': {'amount_min': '10', 'amount_max': '5'},
            'bad date': {'q': 'a', 'from': '2026-13-01'},
            'dates back to front': {'q': 'a', 'from': '2026-02-01', 'to': '2026-01-01'},
            'bank account not a number': {'q': 'a', 'bank_account_id': 'x'},
            'bank account zero': {'q': 'a', 'bank_account_id': '0'},
            'limit zero': {'q': 'a', 'limit': '0'},
            'limit too big': {'q': 'a', 'limit': '501'},
            'negative offset': {'q': 'a', 'offset': '-1'},
        }
        for name, args in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                bank_transactions.search_transactions(self.conn, args)
        self.conn.cursor.assert_not_called()

    def test_blank_parameters_count_as_absent(self) -> None:
        """A form that submits empty boxes is the same as one that omits them."""
        criteria = bank_transactions.parse_search(
            {'q': ' power  bill ', 'amount_min': '', 'amount_max': ' ', 'from': '', 'bank_account_id': ''})
        self.assertEqual(criteria.text, 'power  bill')
        self.assertIsNone(criteria.amount_min)
        self.assertIsNone(criteria.amount_max)
        self.assertIsNone(criteria.from_date)
        self.assertIsNone(criteria.bank_account_id)
        self.assertEqual((criteria.limit, criteria.offset), (bank_transactions.SEARCH_DEFAULT_LIMIT, 0))

    def test_amount_alone_is_enough(self) -> None:
        """An exact amount is a search without any text."""
        criteria = bank_transactions.parse_search({'amount_min': '45.20', 'amount_max': '45.20'})
        self.assertEqual((criteria.amount_min, criteria.amount_max), (Decimal('45.20'), Decimal('45.20')))

    def test_search_calls_the_stored_function_and_shapes_rows(self) -> None:
        """Parameters are passed with casts, and the row is made JSON-ready."""
        self.cursor.fetchall.return_value = [(
            7, 1, 'ANZ Cheque', date(2026, 11, 3), None, Decimal('-45.20'), 'debit', 'COUNTDOWN', None, None,
            None, None, None, None, 'uncategorised debit', 12)]
        rows = bank_transactions.search_transactions(
            self.conn, {'q': 'countdown', 'amount_min': '40', 'from': '2026-11-01', 'bank_account_id': '1', 'limit': '5'})
        statement, params = self.cursor.execute.call_args.args
        self.assertIn('bank.search_bank_transactions', statement)
        self.assertEqual(params, ('countdown', Decimal('40'), None, date(2026, 11, 1), None, 1, 5, 0))
        self.assertEqual(rows[0]['transaction_date'], '2026-11-03')
        self.assertIsNone(rows[0]['processed_date'])
        self.assertEqual(rows[0]['amount'], -45.2)
        self.assertEqual(rows[0]['total_count'], 12)

    def test_failed_search_rolls_back(self) -> None:
        """A database failure must not leave the shared connection mid-transaction."""
        self.cursor.execute.side_effect = RuntimeError('boom')
        with self.assertRaises(RuntimeError):
            bank_transactions.search_transactions(self.conn, {'q': 'a'})
        self.conn.rollback.assert_called_once()


class FakeRuleBreak(psycopg2.errors.InvalidParameterValue):
    """The database's refusal of a pair, with the message and hint the stored function raises."""
    diag = types.SimpleNamespace(message_primary='The amounts must be equal with opposite signs', message_hint='Check both')


class FakeMissing(psycopg2.errors.NoDataFound):
    """The database's report that a transaction does not exist."""
    diag = types.SimpleNamespace(message_primary='Bank transaction not found: 5', message_hint=None)


class FakeNoTransitAccount(psycopg2.errors.ObjectNotInPrerequisiteState):
    """The database's report that no Cash in Transit account is chosen."""
    diag = types.SimpleNamespace(message_primary='No account is chosen for the system role cash_in_transit',
                                 message_hint='Choose it in Setup > System accounts')


class TransferLinkTests(unittest.TestCase):
    """Check the transfer link request validation, the stored function calls and the error mapping.

    Example:
        >>> # python -m unittest discover -s tests -p test_bank_transactions.py
    """

    def setUp(self) -> None:
        """Create a connection with a mock cursor."""
        self.conn = mock.MagicMock()
        self.cursor = self.conn.cursor.return_value

    def test_invalid_bodies_are_rejected_before_the_database(self) -> None:
        """Bad input must never reach a query."""
        for name, body in {'not an object': [], 'missing': {}, 'text': {'linked_transaction_id': '5'},
                           'bool': {'linked_transaction_id': True}, 'zero': {'linked_transaction_id': 0}}.items():
            with self.subTest(name), self.assertRaises(ValueError):
                bank_transactions.link_transfer(self.conn, 1, body)
        self.conn.cursor.assert_not_called()

    def test_link_calls_the_stored_function_and_commits(self) -> None:
        """Both ids are passed with casts, as a manual (not automatic) link, and the posted count comes back."""
        self.cursor.fetchall.return_value = [(1,)]
        self.assertEqual(bank_transactions.link_transfer(self.conn, 12345, {'linked_transaction_id': 12390}), 1)
        statement, params = self.cursor.execute.call_args.args
        self.assertIn('bank.link_transfer_transactions', statement)
        self.assertEqual(params, (12345, 12390))
        self.conn.commit.assert_called_once()

    def test_a_broken_rule_becomes_a_value_error_with_its_hint(self) -> None:
        """The message tells the user what rule the pair broke and what to do."""
        self.cursor.execute.side_effect = FakeRuleBreak('x')
        with self.assertRaisesRegex(ValueError, 'opposite signs Check both'):
            bank_transactions.link_transfer(self.conn, 1, {'linked_transaction_id': 2})
        self.conn.rollback.assert_called_once()

    def test_a_missing_cash_in_transit_account_becomes_a_value_error_with_its_hint(self) -> None:
        """Until the account is chosen, linking is refused with a message that says where to choose it."""
        self.cursor.execute.side_effect = FakeNoTransitAccount('x')
        with self.assertRaisesRegex(ValueError, 'Setup > System accounts'):
            bank_transactions.transfer_link_candidates(self.conn, 1)
        self.conn.rollback.assert_called_once()

    def test_a_missing_transaction_becomes_not_found(self) -> None:
        """A transaction id that does not exist is a 404, not a 500."""
        self.cursor.execute.side_effect = FakeMissing('x')
        with self.assertRaises(bank_transactions.BankTransactionNotFoundError):
            bank_transactions.unlink_transfer(self.conn, 5)

    def test_candidates_are_made_json_ready(self) -> None:
        """Dates become text and amounts numbers."""
        self.cursor.fetchall.return_value = [(
            9, 2, 'ANZ Savings', date(2026, 4, 21), Decimal('21.36'), 'Transfer', None, None, None, None, None, 1)]
        rows = bank_transactions.transfer_link_candidates(self.conn, 7)
        self.assertEqual(rows[0]['transaction_date'], '2026-04-21')
        self.assertEqual(rows[0]['amount'], 21.36)
        self.assertEqual(rows[0]['day_difference'], 1)

    def test_auto_link_returns_the_counts(self) -> None:
        """The pairs linked and the transactions moved to Cash in Transit come back from the stored function."""
        self.cursor.fetchall.return_value = [(3, 4)]
        self.assertEqual(bank_transactions.auto_link_transfers(self.conn), (3, 4))
        self.conn.commit.assert_called_once()


if __name__ == '__main__':
    unittest.main()
