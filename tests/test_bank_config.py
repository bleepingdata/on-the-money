"""Verify validation of the private bank-accounts.json configuration without a database."""

import unittest
from datetime import date

from otm.config.bank_config import parse_bank_config


def _entry(**overrides: object) -> dict:
    """Builds a valid bank account entry, applying overrides."""
    entry = {
        'description': 'Tractor Bank Current Account',
        'type': 'cash',
        'openDate': '2020-01-01',
        'ledgerAccount': {'accountCode': '10101'},
    }
    entry.update(overrides)
    return entry


class ParseBankConfigTests(unittest.TestCase):
    """Check defaults and rejection of invalid bank account configuration.

    Example:
        >>> # python -m unittest discover -s tests -p test_bank_config.py
    """

    def test_defaults_are_derived_from_the_bank_account(self) -> None:
        """A minimal entry gets default close date, ledger name, ledger type and ledger dates."""
        account = parse_bank_config({'bankAccounts': [_entry()]})[0]
        self.assertEqual(account.close_date, date(2099, 12, 31))
        ledger = account.ledger_account
        self.assertEqual(ledger.description, 'Tractor Bank Current Account')
        self.assertEqual(ledger.account_type, 'asset')
        self.assertEqual(ledger.open_date, date(2020, 1, 1))

    def test_debt_and_credit_accounts_default_to_liability(self) -> None:
        """Money owed is posted to a liability ledger account unless overridden."""
        for account_type in ('debt', 'credit'):
            account = parse_bank_config({'bankAccounts': [_entry(type=account_type)]})[0]
            self.assertEqual(account.ledger_account.account_type, 'liability')

    def test_incoming_folder_and_format(self) -> None:
        """The import mapping lives in the same entry; folders must stay inside the private folder."""
        account = parse_bank_config({'bankAccounts': [_entry(incomingFolder='bank-exports\\current',
                                                             format='anz_mortgage_excel')]})[0]
        self.assertEqual(account.incoming_folder, 'bank-exports\\current')
        self.assertEqual(account.file_format, 'anz_mortgage_excel')
        for bad in ({'incomingFolder': '..\\elsewhere'}, {'incomingFolder': 'C:\\elsewhere'}, {'format': 'csv'}):
            with self.subTest(bad), self.assertRaises(ValueError):
                parse_bank_config({'bankAccounts': [_entry(**bad)]})

    def test_invalid_values_are_rejected(self) -> None:
        """Each case names a problem that must stop the deploy before the database is touched."""
        cases = {
            'no accounts': {'bankAccounts': []},
            'unknown type': {'bankAccounts': [_entry(type='savings')]},
            'bad date': {'bankAccounts': [_entry(openDate='01/01/2020')]},
            'close before open': {'bankAccounts': [_entry(closeDate='2019-01-01')]},
            'missing ledger': {'bankAccounts': [_entry(ledgerAccount=None)]},
            'long account code': {'bankAccounts': [_entry(ledgerAccount={'accountCode': '12345678901'})]},
            'duplicate description': {'bankAccounts': [_entry(), _entry(ledgerAccount={'accountCode': '10102'})]},
            'duplicate account code': {'bankAccounts': [_entry(), _entry(description='Other')]},
        }
        for name, data in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                parse_bank_config(data)


if __name__ == '__main__':
    unittest.main()
