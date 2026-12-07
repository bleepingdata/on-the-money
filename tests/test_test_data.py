"""Verify the shipped test data (sample accounts, rules and bank files) and its CLI command without a database."""

import unittest
from pathlib import Path

from otm.cli import build_parser
from otm.config.default_data import load_default_data, load_test_data
from otm.importing.ofx import parse_ofx

_TEMPLATE = Path(__file__).resolve().parents[1] / "template"


class TestDataTests(unittest.TestCase):
    """Check the template's test-data folder.

    Example:
        >>> # python -m unittest discover -s tests -p test_test_data.py
    """

    def test_template_test_data_is_valid(self) -> None:
        """The folder loads, and its bank accounts and rules are the sample set."""
        data = load_test_data(_TEMPLATE / "test-data")
        self.assertEqual([a.description for a in data.bank_accounts],
                         ["Tractor Bank Current Account", "Tractor Bank Savings Account", "Tractor Card", "Tractor Mortgage"])
        self.assertTrue(data.rules)
        self.assertTrue(data.chart_of_accounts)

    def test_bank_accounts_use_chart_accounts_and_stay_inside_the_folder(self) -> None:
        """A ledger code that is in the chart is reused; a new one (the cash accounts) must not clash with it."""
        data = load_test_data(_TEMPLATE / "test-data")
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
        default = {(a.code, a.description) for a in load_default_data(_TEMPLATE / "default-data").chart_of_accounts}
        sample = {(a.code, a.description) for a in load_test_data(_TEMPLATE / "test-data").chart_of_accounts}
        self.assertLessEqual(default - sample, set(), "the test chart starts as a superset of the default chart")

    def test_sample_bank_files_parse(self) -> None:
        """Every shipped OFX sample parses and has transactions."""
        files = sorted((_TEMPLATE / "test-data" / "bank-exports").rglob("*.ofx"))
        self.assertTrue(files)
        for path in files:
            with self.subTest(path.name):
                self.assertTrue(parse_ofx(path.read_bytes()).statement.transactions)

    def test_missing_folder_is_reported(self) -> None:
        """An environment without a test-data folder gets a clear error."""
        with self.assertRaises(FileNotFoundError):
            load_test_data(_TEMPLATE / "no-such-folder")

    def test_cli_has_apply_test_data(self) -> None:
        """The command is wired in and takes an environment."""
        args = build_parser().parse_args(["apply-test-data", "-e", "sample_environment", "--validate-only"])
        self.assertEqual(args.command, "apply-test-data")
        self.assertTrue(args.validate_only)


if __name__ == "__main__":
    unittest.main()
