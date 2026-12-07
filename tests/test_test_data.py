"""Verify the shipped test-data configuration set (sample accounts, rules and bank files) and the CLI command without a database."""

import unittest
from decimal import Decimal
from pathlib import Path

from otm.cli import build_parser
from otm.config.config_set import DEFAULT_CONFIG_SET, load_config_set
from otm.importing.excel import parse_anz_excel
from otm.importing.ofx import parse_ofx

_TEMPLATE = Path(__file__).resolve().parents[1] / "template"
_EXPORTS = _TEMPLATE / "test-data" / "bank-exports"


class TestDataTests(unittest.TestCase):
    """Check the template's test-data folder.

    Example:
        >>> # python -m unittest discover -s tests -p test_test_data.py
    """

    def test_template_test_data_is_valid(self) -> None:
        """The folder is a complete set: it loads with its own types and chart, and has the sample accounts and rules."""
        data = load_config_set(_TEMPLATE / "test-data")
        self.assertEqual([a.description for a in data.bank_accounts],
                         ["Tractor Bank Current Account", "Tractor Bank Savings Account", "Tractor Card", "Tractor Mortgage",
                          "Tractor Everyday Excel", "Tractor Everyday OFX"])
        self.assertTrue(data.rules)
        self.assertTrue(data.chart_of_accounts)

    def test_bank_accounts_use_chart_accounts_and_stay_inside_the_folder(self) -> None:
        """A ledger code that is in the chart is reused; a new one (the cash accounts) must not clash with it."""
        data = load_config_set(_TEMPLATE / "test-data")
        chart_codes = {account.code for account in data.chart_of_accounts}
        for account in data.bank_accounts:
            self.assertTrue(account.incoming_folder.startswith("bank-exports"), account.description)
            if account.account_type != "cash":
                self.assertIn(account.ledger_account.account_code, chart_codes, account.description)

    def test_test_chart_is_its_own_file(self) -> None:
        """The test and default charts start equal but are separate files, so they may diverge."""
        default_chart = _TEMPLATE / "default-data" / "chart-of-accounts.json"
        test_chart = _TEMPLATE / "test-data" / "chart-of-accounts.json"
        self.assertNotEqual(default_chart.resolve(), test_chart.resolve())
        default = {(a.code, a.description) for a in load_config_set(_TEMPLATE / "default-data").chart_of_accounts}
        sample = {(a.code, a.description) for a in load_config_set(_TEMPLATE / "test-data").chart_of_accounts}
        self.assertLessEqual(default - sample, set(), "the test chart starts as a superset of the default chart")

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
        data = load_config_set(_TEMPLATE / "test-data")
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
            load_config_set(_TEMPLATE / "no-such-folder")

    def test_cli_applies_a_named_config_set(self) -> None:
        """One command applies any set; the default set is default-data."""
        args = build_parser().parse_args(["apply-config", "-e", "sample_environment", "--config-set", "test-data",
                                          "--validate-only"])
        self.assertEqual((args.command, args.config_set, args.validate_only), ("apply-config", "test-data", True))
        default_args = build_parser().parse_args(["apply-config", "-e", "sample_environment"])
        self.assertEqual(default_args.config_set, DEFAULT_CONFIG_SET)


if __name__ == "__main__":
    unittest.main()
