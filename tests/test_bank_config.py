"""Verify validation and seeding of the bank-accounts.json default data without a database."""

import unittest
from datetime import date
from decimal import Decimal

from otm.config.bank_config import insert_missing_bank_accounts, parse_bank_config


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

    def test_opening_balance_defaults_to_zero_and_accepts_signed_amounts(self) -> None:
        """The opening balance is optional, may be negative, and must be a number with at most 2 decimals."""
        self.assertEqual(parse_bank_config({'bankAccounts': [_entry()]})[0].opening_balance, Decimal('0'))
        for raw, expected in ((1234.5, Decimal('1234.5')), (-50, Decimal('-50')), ('10.25', Decimal('10.25'))):
            with self.subTest(raw):
                self.assertEqual(parse_bank_config({'bankAccounts': [_entry(openingBalance=raw)]})[0].opening_balance, expected)
        for bad in (True, 'abc', 1.005, 1e15, [1]):
            with self.subTest(bad), self.assertRaises(ValueError):
                parse_bank_config({'bankAccounts': [_entry(openingBalance=bad)]})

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


class _FakeCursor:
    """Records executed statements and answers each lookup the seeding code makes."""

    def __init__(self, existing_bank_account: bool = False) -> None:
        self.calls: list[tuple[str, dict]] = []
        self._existing = existing_bank_account
        self._row: tuple | None = None

    def execute(self, statement: str, params: dict) -> None:
        self.calls.append((statement, params))
        if 'insert into bank.account ' in statement:
            self._row = None if self._existing else (10,)
        elif 'insert into books.account' in statement:
            self._row = (20,)
        elif 'description = %(description)s' in statement:
            self._row = (30,)
        else:
            self._row = None

    def fetchone(self) -> tuple | None:
        return self._row

    def posted(self) -> list[dict]:
        return [params for statement, params in self.calls if 'insert_gl_entry_basic' in statement]


class SeedBankAccountsTests(unittest.TestCase):
    """Check that bank accounts are only ever seeded, and that opening balances post the right way round.

    Example:
        >>> # python -m unittest discover -s tests -p test_bank_config.py
    """

    def test_existing_bank_account_is_left_alone(self) -> None:
        """Nothing but the insert attempt runs, so an edited file cannot change a deployed account."""
        cursor = _FakeCursor(existing_bank_account=True)
        created = insert_missing_bank_accounts(cursor, parse_bank_config({'bankAccounts': [_entry(openingBalance=100)]}))
        self.assertEqual(created, 0)
        self.assertEqual(len(cursor.calls), 1)

    def test_opening_balance_direction(self) -> None:
        """Positive cash debits the ledger account; positive debt credits it; negative amounts reverse both."""
        cases = (('cash', 100, 20, 30), ('cash', -100, 30, 20), ('debt', 100, 30, 20), ('debt', -100, 20, 30))
        for account_type, balance, debit_id, credit_id in cases:
            with self.subTest(account_type=account_type, balance=balance):
                cursor = _FakeCursor()
                accounts = parse_bank_config({'bankAccounts': [_entry(type=account_type, openingBalance=balance)]})
                self.assertEqual(insert_missing_bank_accounts(cursor, accounts), 1)
                posted = cursor.posted()[0]
                self.assertEqual((posted['debit_account_id'], posted['credit_account_id']), (debit_id, credit_id))
                self.assertEqual(posted['amount'], abs(Decimal(balance)))

    def test_zero_balance_posts_nothing(self) -> None:
        """A new account without an opening balance only gets its rows."""
        cursor = _FakeCursor()
        insert_missing_bank_accounts(cursor, parse_bank_config({'bankAccounts': [_entry()]}))
        self.assertEqual(cursor.posted(), [])


if __name__ == '__main__':
    unittest.main()
