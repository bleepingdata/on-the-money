"""Verify the account administration logic against a mocked database connection."""

import unittest
from datetime import date
from unittest import mock

import psycopg2.errors

from otm.web import accounts


def ledger_row(account_id: int = 13, description: str = 'Savings', account_type: str = 'asset',
               transaction_count: int = 0, is_linked: bool = False, is_system_account: bool = False) -> tuple:
    """A books account row as get_ledger_account selects it."""
    return (account_id, '10201     ', description, account_type, date(2024, 1, 1), date(2099, 12, 31),
            transaction_count, is_linked, is_system_account)


def ledger_body(**overrides) -> dict:
    """A valid ledger account request body."""
    body = {'account_code': '10201', 'description': 'Savings', 'account_type': 'asset', 'open_date': '2024-01-01'}
    body.update(overrides)
    return body


class AccountTests(unittest.TestCase):
    """Check validation, protection rules, conflicts and the bank account add flow.

    Example:
        >>> # python -m unittest discover -s tests -p test_accounts.py
    """

    def setUp(self) -> None:
        """Create a connection with a mock cursor."""
        self.conn = mock.MagicMock()
        self.cursor = self.conn.cursor.return_value

    def test_invalid_ledger_bodies_are_rejected_before_the_database(self) -> None:
        """Bad input must never reach a query."""
        cases = {
            'not an object': [],
            'missing code': ledger_body(account_code=''),
            'bad code': ledger_body(account_code='has space'),
            'long code': ledger_body(account_code='12345678901'),
            'missing description': ledger_body(description=None),
            'bad date': ledger_body(open_date='01/01/2024'),
            'close before open': ledger_body(close_date='2023-01-01'),
        }
        for name, body in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                accounts.add_ledger_account(self.conn, body)
        self.conn.cursor.assert_not_called()

    def test_protected_ledger_account_keeps_code_description_and_type(self) -> None:
        """Stored functions look built-in accounts up by name, so they can only change dates, and cannot be deleted."""
        self.cursor.fetchone.return_value = ledger_row(10, 'Cash')
        with self.assertRaises(accounts.AccountConflictError):
            accounts.update_ledger_account(self.conn, 10, ledger_body(description='Petty cash'))
        with self.assertRaises(accounts.AccountConflictError):
            accounts.delete_ledger_account(self.conn, 10)
        self.conn.commit.assert_not_called()

        self.cursor.fetchone.side_effect = [ledger_row(10, 'Cash'), (1,)]
        accounts.update_ledger_account(self.conn, 10, ledger_body(description='Cash', close_date='2030-01-01'))
        self.conn.commit.assert_called_once()

    def test_system_account_is_protected_whatever_its_name(self) -> None:
        """The account chosen as Cash in Transit keeps its type and cannot be deleted, even if renamed."""
        self.cursor.fetchone.return_value = ledger_row(20, 'Money Moving', is_system_account=True)
        with self.assertRaises(accounts.AccountConflictError):
            accounts.update_ledger_account(self.conn, 20, ledger_body(description='Money Moving', account_type='liability'))
        with self.assertRaises(accounts.AccountConflictError):
            accounts.delete_ledger_account(self.conn, 20)
        self.conn.commit.assert_not_called()

    def test_account_type_is_fixed_once_the_account_is_used(self) -> None:
        """Changing asset to liability under existing entries or a bank link would change their meaning."""
        for current in (ledger_row(transaction_count=3), ledger_row(is_linked=True)):
            self.cursor.fetchone.return_value = current
            with self.subTest(current=current), self.assertRaises(accounts.AccountConflictError):
                accounts.update_ledger_account(self.conn, 13, ledger_body(account_type='liability'))

    def test_duplicates_and_accounts_in_use_are_conflicts(self) -> None:
        """A repeated code and a referenced account are reported as conflicts, not server errors."""
        self.cursor.fetchone.return_value = (1,)
        self.cursor.execute.side_effect = [None, psycopg2.errors.UniqueViolation()]
        with self.assertRaises(accounts.AccountConflictError):
            accounts.add_ledger_account(self.conn, ledger_body())

        self.cursor.fetchone.side_effect = None
        self.cursor.fetchone.return_value = ledger_row()
        self.cursor.execute.side_effect = [None, psycopg2.errors.ForeignKeyViolation()]
        with self.assertRaises(accounts.AccountConflictError):
            accounts.delete_ledger_account(self.conn, 13)

    def test_missing_accounts_are_reported(self) -> None:
        """Reading, updating or deleting an unknown id is a not-found."""
        self.cursor.fetchone.return_value = None
        with self.assertRaises(accounts.AccountNotFoundError):
            accounts.get_ledger_account(self.conn, 99)
        with self.assertRaises(accounts.AccountNotFoundError):
            accounts.delete_ledger_account(self.conn, 99)
        with self.assertRaises(accounts.AccountNotFoundError):
            accounts.get_bank_account(self.conn, 99)

    def test_invalid_bank_account_bodies_are_rejected_before_the_database(self) -> None:
        """The same rules as bank-accounts.json apply, so the app and default data cannot disagree."""
        body = {'description': 'Savings', 'account_type': 'cash', 'bank': 'anz', 'open_date': '2024-01-01',
                'ledger_account_code': '10102'}
        cases = {
            'not an object': 5,
            'missing description': {**body, 'description': ''},
            'missing bank': {**body, 'bank': ''},
            'unknown type': {**body, 'account_type': 'savings'},
            'missing ledger code': {**body, 'ledger_account_code': ''},
            'bad ledger type': {**body, 'ledger_account_type': 'equity'},
            'bad balance': {**body, 'opening_balance': 'lots'},
            'three decimals': {**body, 'opening_balance': '1.001'},
        }
        for name, data in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                accounts.add_bank_account(self.conn, data)
        self.conn.cursor.assert_not_called()

    def test_add_bank_account_refuses_an_existing_description(self) -> None:
        """Default-data seeding silently skips existing accounts; the app must say so instead."""
        self.cursor.fetchone.return_value = (1,)
        with self.assertRaises(accounts.AccountConflictError):
            accounts.add_bank_account(self.conn, {'description': 'Savings', 'account_type': 'cash', 'bank': 'anz',
                                                  'open_date': '2024-01-01', 'ledger_account_code': '10102'})
        self.conn.commit.assert_not_called()
        self.conn.rollback.assert_called()

    def test_add_bank_account_uses_the_default_data_insert_code(self) -> None:
        """A new account is created through insert_missing_bank_accounts, then committed once."""
        # bank description free, ledger code free, ledger description free, then the new bank account id
        self.cursor.fetchone.side_effect = [None, None, None, (7,)]
        with mock.patch.object(accounts.bank_config, 'insert_missing_bank_accounts', return_value=1) as insert:
            bank_account_id = accounts.add_bank_account(self.conn, {
                'description': 'Savings', 'account_type': 'cash', 'bank': 'anz', 'open_date': '2024-01-01',
                'ledger_account_code': '10102', 'opening_balance': 500})
        self.assertEqual(bank_account_id, 7)
        config = insert.call_args.args[1][0]
        self.assertEqual((config.description, config.ledger_account.description, str(config.opening_balance)),
                         ('Savings', 'Savings', '500'))
        self.conn.commit.assert_called_once()

    def test_add_bank_account_reuses_an_unused_chart_account_of_the_same_type(self) -> None:
        """The shipped Mortgage liability can be the ledger account of a debt bank account, as in the default data."""
        # bank description free, then the existing unused liability with that code, then the new bank account id
        self.cursor.fetchone.side_effect = [None, ('Mortgage', 'liability', False), (7,)]
        with mock.patch.object(accounts.bank_config, 'insert_missing_bank_accounts', return_value=1) as insert:
            accounts.add_bank_account(self.conn, {
                'description': 'My Mortgage', 'account_type': 'debt', 'bank': 'anz', 'open_date': '2024-01-01',
                'ledger_account_code': '20001', 'opening_balance': 450000})
        insert.assert_called_once()
        self.conn.commit.assert_called_once()

    def test_add_bank_account_refuses_a_ledger_account_it_cannot_reuse(self) -> None:
        """Linked, built-in and wrong-type ledger accounts are conflicts, and nothing is saved."""
        cases = {
            'linked to another bank account': ('Mortgage', 'liability', True),
            'built in': ('Cash', 'asset', False),
            'wrong type': ('Shares', 'asset', False),
        }
        for name, existing in cases.items():
            with self.subTest(name):
                self.cursor.fetchone.side_effect = [None, existing]
                with mock.patch.object(accounts.bank_config, 'insert_missing_bank_accounts') as insert, \
                        self.assertRaises(accounts.AccountConflictError):
                    accounts.add_bank_account(self.conn, {
                        'description': 'My Mortgage', 'account_type': 'debt', 'bank': 'anz', 'open_date': '2024-01-01',
                        'ledger_account_code': '20001'})
                insert.assert_not_called()
        self.conn.commit.assert_not_called()


if __name__ == '__main__':
    unittest.main()
