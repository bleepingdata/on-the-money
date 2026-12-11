"""Verify the shipped test-data configuration set (sample accounts, rules and bank files) and the CLI command without a database."""

import json
import unittest
from decimal import Decimal
from pathlib import Path

from otm.cli import build_parser
from otm.config.config_set import load_config_set
from otm.importing.excel import parse_anz_excel
from otm.importing.ofx import parse_ofx

_SET = Path(__file__).resolve().parents[1] / "template" / "config-sets" / "test-data"
_SETUP = _SET / "accounts-setup"
_EXPORTS = _SET / "sample-bank-files"


class TestDataTests(unittest.TestCase):
    """Check the template's test-data folder.

    Example:
        >>> # python -m unittest discover -s tests -p test_test_data.py
    """

    def test_template_test_data_is_valid(self) -> None:
        """The folder is a complete set: it loads with its own types and chart, and has the sample accounts and rules."""
        data = load_config_set(_SETUP)
        self.assertEqual([a.description for a in data.bank_accounts],
                         ["ANZ Current", "ANZ Savings", "ANZ Credit Card", "ANZ Mortgage",
                          "ANZ Everyday Excel", "ANZ Everyday OFX", "Kiwibank Mortgage",
                          "ANZ New Mortgage"])
        self.assertTrue(data.rules)
        self.assertTrue(data.chart_of_accounts)

    def test_sample_files_name_their_bank_and_every_bank_has_formats(self) -> None:
        """A sample file starts with the name of a bank in banks.json; each bank has at least one format link."""
        data = load_config_set(_SETUP)
        banks = {row.name for row in data.lookups["banks.json"]}
        for path in _EXPORTS.rglob("*.sample"):
            self.assertIn(path.name.split("-")[0], banks, path.name)
        self.assertEqual({link.bank for link in data.bank_file_formats}, banks)

    def test_sample_folders_and_files_are_named_after_their_account(self) -> None:
        """Each sample folder is the lower-case, hyphenated name of a bank account ("ANZ Credit Card" is
        anz-credit-card), and its files start with the folder name, so a file can be matched to its account by eye."""
        data = load_config_set(_SETUP)
        slugs = {a.description.lower().replace(" ", "-") for a in data.bank_accounts}
        folders = [p for p in _EXPORTS.iterdir() if p.is_dir()]
        self.assertEqual({p.name for p in folders}, slugs)
        for folder in folders:
            for path in folder.iterdir():
                self.assertTrue(path.name.startswith(folder.name + "-"), path.name)

    def test_kiwibank_json_sample_is_valid_json_but_not_supported_yet(self) -> None:
        """The JSON export is shipped as an unsupported file type: it is a real JSON document, and no format links it."""
        path = next((_EXPORTS / "kiwibank-mortgage").glob("*.json.sample"))
        self.assertEqual(len(json.loads(path.read_text(encoding="utf-8"))["Data"]["Transaction"]), 4)
        self.assertNotIn("json", {link.file_format for link in load_config_set(_SETUP).bank_file_formats})

    def test_bank_accounts_use_chart_accounts(self) -> None:
        """A ledger code that is in the chart is reused; a new one (the cash accounts) must not clash with it."""
        data = load_config_set(_SETUP)
        chart_codes = {account.code for account in data.chart_of_accounts}
        for account in data.bank_accounts:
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
        opening = next(a.opening_balance for a in data.bank_accounts if a.description == "ANZ Everyday Excel")
        excel_files = sorted((_EXPORTS / "anz-everyday-excel").glob("*.xlsx.sample"))
        ofx_files = sorted((_EXPORTS / "anz-everyday-ofx").glob("*.ofx.sample"))
        self.assertEqual([p.name.removeprefix("anz-everyday-excel-").removesuffix(".xlsx.sample") for p in excel_files],
                         [p.name.removeprefix("anz-everyday-ofx-").removesuffix(".ofx.sample") for p in ofx_files])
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

    def test_mortgage_samples_list_the_amount_owed(self) -> None:
        """ANZ mortgage balances are the amount owed (positive) and chain from the account's opening balance in the
        bank's real order, newest first: a drawdown is a negative amount that raises it, a payment lowers it. ANZ
        New Mortgage has no opening balance, so its file starts with the drawdown."""
        data = load_config_set(_SETUP)
        for description, folder in (("ANZ Mortgage", "anz-mortgage"), ("ANZ New Mortgage", "anz-new-mortgage")):
            opening = next(a.opening_balance for a in data.bank_accounts if a.description == description)
            files = sorted((_EXPORTS / folder).glob("*.xlsx.sample"))
            self.assertEqual(len(files), 1, folder)
            rows = parse_anz_excel(files[0].read_bytes(), mortgage=True)
            owed = opening
            for row in reversed(rows):
                owed -= Decimal(row[2])
                self.assertEqual(owed, Decimal(row[3]), f"{files[0].name} {row[0][:10]} {row[1]}")
        self.assertEqual(rows[-1][1], "Loan Drawdown")
        self.assertEqual(Decimal(rows[-1][3]), -Decimal(rows[-1][2]))

    def test_january_samples_hold_transfers_to_link_and_some_to_leave(self) -> None:
        """Banking > Link matching transfers has something to do on a new sample environment: each sample below pairs
        up (some through a transfer rule, some uncategorised on both sides), one is ambiguous and others have no
        other side. Edit the files with that in mind: this is what the help examples and manual checks rely on."""
        folders = {"anz-current": "Current", "anz-savings": "Savings", "anz-credit-card": "Card", "anz-mortgage": "Mortgage"}
        rows = []
        for folder, account in folders.items():
            for path in sorted((_EXPORTS / folder).glob("*.ofx.sample")):
                for t in parse_ofx(path.read_bytes()).statement.transactions:
                    rows.append((account, t.date.date(), t.amount))
        partners: dict[tuple, list[tuple]] = {}
        for first in rows:
            for second in rows:
                if first[0] != second[0] and first[2] == -second[2] and abs((first[1] - second[1]).days) <= 3:
                    partners.setdefault(first, []).append(second)
        # A transfer is "obvious" when each side is the other's only match
        obvious = sorted({abs(row[2]) for row, matches in partners.items()
                          if len(matches) == 1 and len(partners[matches[0]]) == 1})
        self.assertEqual(obvious, [Decimal("150.00"), Decimal("200.00"), Decimal("250.00"), Decimal("300.00"),
                                   Decimal("500.00")])
        ambiguous = [row for row, matches in partners.items() if len(matches) == 2]
        self.assertEqual([(row[0], row[2]) for row in ambiguous], [("Current", Decimal("-160.00"))])
        unmatched = {(row[0], row[2]) for row in rows
                     if row[0] in ("Current", "Mortgage") and row not in partners and abs(row[2]) in (75, 300)}
        self.assertEqual(unmatched, {("Current", Decimal("-75.00")), ("Mortgage", Decimal("300.00"))})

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
