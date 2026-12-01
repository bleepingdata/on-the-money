"""Verify validation of the default-data JSON files, including the shipped template, without a database."""

import unittest
from pathlib import Path

from otm.config.default_data import LOOKUPS, load_default_data, parse_chart_of_accounts, parse_lookup

TEMPLATE_DEFAULT_DATA = Path(__file__).resolve().parents[1] / 'template' / 'default-data'


class DefaultDataTests(unittest.TestCase):
    """Check the template data and the rejection of invalid default data.

    Example:
        >>> # python -m unittest discover -s tests -p test_default_data.py
    """

    def test_template_default_data_is_valid(self) -> None:
        """What init-environment.ps1 copies must load, and its chart must only use defined ledger types."""
        data = load_default_data(TEMPLATE_DEFAULT_DATA)
        ledger_types = {row.name for row in data.lookups['ledger-account-types.json']}
        self.assertTrue({account.type_name for account in data.chart_of_accounts} <= ledger_types)
        self.assertEqual(data.chart_of_accounts[0].account_id, 0)

    def test_template_gl_types_match_the_ids_used_by_the_code(self) -> None:
        """Stored functions and bank_config post types 1 (the column default), 2 and 3, so the template must define them."""
        data = load_default_data(TEMPLATE_DEFAULT_DATA)
        gl_types = {row.row_id: row.name for row in data.lookups['gl-types.json']}
        self.assertEqual(gl_types, {1: 'journal-entry', 2: 'bank-transaction', 3: 'system-generated'})

    def test_template_bank_accounts_are_seeded_against_the_template_chart(self) -> None:
        """The sample bank accounts must load, and the chart must hold the equity account opening balances post against."""
        data = load_default_data(TEMPLATE_DEFAULT_DATA)
        self.assertTrue(data.bank_accounts)
        self.assertIn('Opening Balance Equity', {account.description for account in data.chart_of_accounts})

    def test_invalid_lookup_files_are_rejected(self) -> None:
        """Each case would otherwise fail halfway through a deploy or silently skip a row."""
        spec = LOOKUPS[1]
        row = {'id': 1, 'name': 'a', 'description': 'A'}
        cases = {
            'empty': {'ledgerAccountTypes': []},
            'wrong root key': {'types': [row]},
            'negative id': {'ledgerAccountTypes': [{**row, 'id': -1}]},
            'text id': {'ledgerAccountTypes': [{**row, 'id': '1'}]},
            'duplicate id': {'ledgerAccountTypes': [row, {**row, 'name': 'b', 'description': 'B'}]},
            'duplicate name': {'ledgerAccountTypes': [row, {**row, 'id': 2, 'description': 'B'}]},
            'missing description': {'ledgerAccountTypes': [{'id': 1, 'name': 'a'}]},
        }
        for name, data in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                parse_lookup(data, spec)

    def test_invalid_chart_of_accounts_is_rejected(self) -> None:
        """Codes, descriptions and ids must be unique; dates must be sensible."""
        account = {'code': '10001', 'type': 'asset', 'description': 'Cash', 'openDate': '2017-01-01'}
        cases = {
            'duplicate code': {'accounts': [account, {**account, 'description': 'Other'}]},
            'duplicate description': {'accounts': [account, {**account, 'code': '10002'}]},
            'long code': {'accounts': [{**account, 'code': '12345678901'}]},
            'missing open date': {'accounts': [{k: v for k, v in account.items() if k != 'openDate'}]},
            'close before open': {'accounts': [{**account, 'closeDate': '2016-01-01'}]},
        }
        for name, data in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                parse_chart_of_accounts(data)


if __name__ == '__main__':
    unittest.main()
