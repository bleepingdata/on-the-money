"""Verify the report period checks and data access against a mocked database connection."""

import unittest
from datetime import date
from decimal import Decimal
from unittest import mock

from otm.web import reports


class ReportsTests(unittest.TestCase):
    """Check request validation, the stored function calls and the report registry.

    Example:
        >>> # python -m unittest discover -s tests -p test_reports.py
    """

    def setUp(self) -> None:
        """Create a connection with a mock cursor."""
        self.conn = mock.MagicMock()
        self.cursor = self.conn.cursor.return_value

    def test_balance_period_accepts_a_date_or_a_range(self) -> None:
        """A balance at a date has no from; a movement has both."""
        self.assertEqual(reports.parse_balance_period({'to': '2026-06-30'}), (None, date(2026, 6, 30)))
        self.assertEqual(reports.parse_balance_period({'from': '2026-04-01', 'to': '2026-06-30'}),
                         (date(2026, 4, 1), date(2026, 6, 30)))
        self.assertEqual(reports.parse_balance_period({'from': '', 'to': '2026-06-30'}), (None, date(2026, 6, 30)))

    def test_balance_period_rejects_bad_requests(self) -> None:
        """A missing, malformed or reversed date is refused before any query."""
        cases = {
            'no to': {},
            'blank to': {'to': ' '},
            'bad to': {'to': '30/06/2026'},
            'bad from': {'from': 'x', 'to': '2026-06-30'},
            'reversed': {'from': '2026-07-01', 'to': '2026-06-30'},
        }
        for name, args in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                reports.parse_balance_period(args)
        self.conn.cursor.assert_not_called()

    def test_valid_period_only_passes_a_year_and_month(self) -> None:
        """The back link from a ledger page keeps only a well-formed period."""
        self.assertEqual(reports.valid_period('2026-06'), '2026-06')
        for bad in (None, '', '2026-13', '2026-00', '2026-6', '2026-06-01', '"><script>'):
            with self.subTest(bad=bad):
                self.assertIsNone(reports.valid_period(bad))

    def test_valid_span_only_passes_a_known_span(self) -> None:
        """The profit and loss back link keeps only month, ytd or year."""
        for good in ('month', 'ytd', 'year'):
            self.assertEqual(reports.valid_span(good), good)
        for bad in (None, '', 'decade', 'YTD'):
            with self.subTest(bad=bad):
                self.assertIsNone(reports.valid_span(bad))

    def test_find_looks_a_report_up_by_slug(self) -> None:
        """Unknown or missing slugs give no report, so the ledger page falls back to the chart of accounts."""
        self.assertEqual(reports.find('bank-accounts-summary').endpoint, 'bank_accounts_summary_page')
        self.assertEqual(reports.find('balance-sheet').endpoint, 'balance_sheet_page')
        self.assertEqual(reports.find('net-worth').endpoint, 'net_worth_page')
        self.assertEqual(reports.find('profit-and-loss').endpoint, 'profit_and_loss_page')
        self.assertEqual(reports.find('net-worth-trend').endpoint, 'net_worth_trend_page')
        self.assertIsNone(reports.find('no-such-report'))
        self.assertIsNone(reports.find(None))

    def test_balances_are_read_through_the_stored_function(self) -> None:
        """Dates are passed with explicit casts and amounts come back as floats."""
        self.cursor.fetchall.return_value = [
            (1, '10001', 'ANZ Cheque', 'asset', date(2020, 1, 1), date(2999, 12, 31), Decimal('1234.50')),
        ]
        result = reports.get_account_balances(self.conn, None, date(2026, 6, 30))
        statement, params = self.cursor.execute.call_args.args
        self.assertIn('books.get_account_balances(%s::date, %s::date)', statement)
        self.assertEqual(params, (None, date(2026, 6, 30)))
        self.assertEqual(result, [{'account_id': 1, 'account_code': '10001', 'description': 'ANZ Cheque',
                                   'account_type': 'asset', 'open_date': '2020-01-01',
                                   'close_date': '2999-12-31', 'balance': 1234.5}])
        self.cursor.close.assert_called_once()

    def test_trend_request_defaults_to_twelve_months(self) -> None:
        """Months is optional, whole and limited; a bad request is refused before any query."""
        self.assertEqual(reports.parse_trend_request({'to': '2026-11-30'}), (date(2026, 11, 30), 12))
        self.assertEqual(reports.parse_trend_request({'to': '2026-11-30', 'months': '1'}), (date(2026, 11, 30), 1))
        self.assertEqual(reports.parse_trend_request({'to': '2026-11-30', 'months': '120'}), (date(2026, 11, 30), 120))
        cases = {
            'no to': {},
            'bad to': {'to': 'x'},
            'zero months': {'to': '2026-11-30', 'months': '0'},
            'too many months': {'to': '2026-11-30', 'months': '121'},
            'not a number': {'to': '2026-11-30', 'months': 'abc'},
            'fraction': {'to': '2026-11-30', 'months': '1.5'},
        }
        for name, args in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                reports.parse_trend_request(args)
        self.conn.cursor.assert_not_called()

    def test_net_worth_by_month_is_read_through_the_stored_function(self) -> None:
        """Parameters are cast, amounts become floats and dates become ISO strings."""
        self.cursor.fetchall.return_value = [
            (date(2026, 10, 31), Decimal('7000.00'), Decimal('400.00'), Decimal('6600.00')),
            (date(2026, 11, 30), Decimal('7600.00'), Decimal('400.00'), Decimal('7200.00')),
        ]
        result = reports.get_net_worth_by_month(self.conn, date(2026, 11, 30), 12)
        statement, params = self.cursor.execute.call_args.args
        self.assertIn('books.get_net_worth_by_month(%s::date, %s::int, %s::boolean)', statement)
        self.assertEqual(params, (date(2026, 11, 30), 12, False))
        self.assertTrue(reports.parse_exclude_revaluations({'exclude_revaluations': 'TRUE'}))
        self.assertFalse(reports.parse_exclude_revaluations({}))
        with self.assertRaises(ValueError):
            reports.parse_exclude_revaluations({'exclude_revaluations': 'maybe'})
        self.assertEqual(result[1], {'month_end': '2026-11-30', 'assets': 7600.0, 'liabilities': 400.0, 'net_worth': 7200.0})
        self.cursor.close.assert_called_once()
        reports.get_net_worth_by_month(self.conn, date(2026, 11, 30), 12, True)
        self.assertEqual(self.cursor.execute.call_args.args[1], (date(2026, 11, 30), 12, True))

    def test_date_range_is_empty_for_an_empty_ledger(self) -> None:
        """An empty ledger gives no dates, and a populated one gives ISO dates."""
        self.cursor.fetchone.return_value = (None, None)
        self.assertEqual(reports.get_date_range(self.conn), {'first_date': None, 'last_date': None})
        self.cursor.fetchone.return_value = (date(2024, 1, 3), date(2026, 11, 30))
        self.assertEqual(reports.get_date_range(self.conn), {'first_date': '2024-01-03', 'last_date': '2026-11-30'})


if __name__ == '__main__':
    unittest.main()
