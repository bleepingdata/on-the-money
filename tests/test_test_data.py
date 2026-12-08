"""Verify the shipped test-data configuration set (sample accounts, rules and bank files) and the CLI command without a database."""

import unittest
from decimal import Decimal
from pathlib import Path

from otm.cli import build_parser
from otm.config.config_set import load_config_set
from otm.importing.excel import parse_anz_excel
from otm.importing.ofx import parse_ofx

_SET = Path(__file__).resolve().parents[1] / "template" / "config-sets" / "test-data"
_SETUP = _SET / "accounts-setup"
_EXPORTS = _SET / "bank-exports"


class TestDataTests(unittest.TestCase):
    """Check the template's test-data folder.

    Example:
        >>> # python -m unittest discover -s tests -p test_test_data.py
    """

    def test_template_test_data_is_valid(self) -> None:
        """The folder is a complete set: it loads with its own types and chart, and has the sample accounts and rules."""
        data = load_config_set(_SETUP)
        self.assertEqual([a.description for a in data.bank_accounts],
                         ["Tractor Bank Current Account", "Tractor Bank Savings Account", "Tractor Card", "Tractor Mortgage",
                          "Tractor Everyday Excel", "Tractor Everyday OFX"])
        self.assertTrue(data.rules)
        self.assertTrue(data.chart_of_accounts)

    def test_bank_accounts_use_chart_accounts_and_stay_inside_the_folder(self) -> None:
        """A ledger code that is in the chart is reused; a new one (the cash accounts) must not clash with it."""
        data = load_config_set(_SETUP)
        chart_codes = {account.code for account in data.chart_of_accounts}
        for account in data.bank_accounts:
            self.assertTrue(account.incoming_folder.startswith("bank-exports"), account.description)
            if account.account_type != "cash":
                self.assertIn(account.ledger_account.account_code, chart_codes, account.description)

    def test_sample_bank_files_parse(self) -> None:
        """Every shipped OFX sample parses and has transactions."""
        files = sorted(_EXPORTS.rglob("*.ofx.sample"))
        self.assertTrue(files)
        for path in files:
            with self.subTest(path.name):
                self.assertTrue(parse_ofx(path.read_bytes()).statement.transactions)

    def test_everyday_samples_follow_the_banks_order(self) -> None:
        """The Excel balances chain from the opening balance in the bank's order, and the OFX files list the same
        transactions: both are newest first, and some transactions are processed in a later month than they were made."""
        data = load_config_set(_SETUP)
        opening = next(a.opening_balance for a in data.bank_accounts if a.description == "Tractor Everyday Excel")
        excel_files = sorted((_EXPORTS / "tractor-everyday-excel").glob("*.xlsx.sample"))
        ofx_files = sorted((_EXPORTS / "tractor-everyday-ofx").glob("*.ofx.sample"))
        self.assertEqual([p.name.removesuffix(".xlsx.sample") for p in excel_files],
                         [p.name.removesuffix(".ofx.sample") for p in ofx_files])
        self.assertEqual(len(excel_files), 3)

        balance = opening
        is_processed_later = False
        for excel_path, ofx_path in zip(excel_files, ofx_files):
            rows = parse_anz_excel(excel_path.read_bytes())
            transactions = parse_ofx(ofx_path.read_bytes()).statement.transactions
            self.assertEqual([Decimal(row[7]) for row in rows], [t.amount for t in transactions], excel_path.name)
            # Files are newest first, so read each one backwards to follow the bank's real order
            for row in reversed(rows):
                balance += Decimal(row[7])
                self.assertEqual(balance, Decimal(row[8]), f"{excel_path.name} {row[3]}")
                is_processed_later = is_processed_later or row[0][:7] != row[1][:7]
        self.assertTrue(is_processed_later, "a sample transaction should be processed in a later month than it was made")

    def test_missing_folder_is_reported(self) -> None:
        """An environment without the configuration set folder gets a clear error."""
        with self.assertRaises(FileNotFoundError):
            load_config_set(_SET / "no-such-folder")

    def test_cli_applies_the_environments_setup(self) -> None:
        """One command applies the private accounts-setup folder, whichever set it came from."""
        args = build_parser().parse_args(["apply-config", "-e", "sample_environment", "--validate-only"])
        self.assertEqual((args.command, args.validate_only), ("apply-config", True))

    def test_set_is_laid_out_like_the_private_folder(self) -> None:
        """A set holds the connection string template, its setup data and its sample bank files."""
        self.assertTrue((_SET / "connection_strings.py.template").is_file())
        self.assertTrue((_SET / "README.md").is_file())
        self.assertTrue((_SETUP / "chart-of-accounts.json").is_file())
        self.assertTrue((_SET.parent / "default-data" / "connection_strings.py.template").is_file())


if __name__ == "__main__":
    unittest.main()
