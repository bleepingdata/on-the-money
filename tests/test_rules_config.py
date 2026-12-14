"""Verify rules.json parsing, rule export and the configuration zip without a database."""

import datetime
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from otm.config.config_set import parse_dates, parse_system_accounts
from otm.config.export import build_zip, write_zip
from otm.config.rules_config import export_rules, insert_missing_rules, load_rules, parse_rules

_TEMPLATE_RULES = Path(__file__).resolve().parent.parent / "template" / "config-sets" / "default-data" / "accounts-setup" / "rules.json"
_TEST_DATA_RULES = Path(__file__).resolve().parent.parent / "template" / "config-sets" / "test-data" / "accounts-setup" / "rules.json"


def _rule(**changes: object) -> dict:
    """A valid rules.json entry with the given fields changed."""
    return {"type": "expense", "cashAccount": "Cash", "account": "Other Expense", **changes}


class ParseRulesTests(unittest.TestCase):
    """Check the rules.json validation and the defaults it applies.

    Example:
        >>> # python -m unittest discover -s tests -p test_rules_config.py
    """

    def test_template_rules_are_valid(self) -> None:
        """The minimal rules new environments start with load, and the test data's richer set loads too."""
        rules = load_rules(_TEMPLATE_RULES)
        self.assertTrue(rules)
        sample_rules = load_rules(_TEST_DATA_RULES)
        self.assertGreater(len(sample_rules), 5)
        self.assertEqual(len({rule.identity() for rule in sample_rules}), len(sample_rules))

    def test_direction_defaults_follow_the_rule_type(self) -> None:
        """Expenses and asset purchases are withdrawals, income and transfers in are deposits."""
        rules = parse_rules({"rules": [
            _rule(match={"type": "a"}),
            _rule(type="income", account="Salary", match={"type": "b"}),
            _rule(type="asset-purchase", account="Shares", match={"type": "c", "isDeposit": True}),
            _rule(type="transfer-in", account=None, match={"type": "d"}),
            _rule(type="transfer-out", account=None, match={"type": "e"}),
            _rule(match={"type": "f", "isDeposit": None}),
        ]})
        self.assertEqual([rule.is_deposit for rule in rules], [False, True, False, True, False, None])

    def test_invalid_rules_are_rejected(self) -> None:
        """A typo in a field name must not silently widen what a rule matches."""
        cases = {
            "not an object": {"rules": ["x"]},
            "no rules list": {"things": []},
            "unknown rule field": {"rules": [_rule(acount="x")]},
            "unknown match field": {"rules": [_rule(match={"detials": "x"})]},
            "unknown type": {"rules": [_rule(type="refund")]},
            "no account": {"rules": [{"type": "expense", "cashAccount": "Cash"}]},
            "bank account and type": {"rules": [_rule(match={"bankAccount": "ANZ", "bankAccountType": "cash"})]},
            "priority text": {"rules": [_rule(priority="high")]},
            "priority too big": {"rules": [_rule(priority=40000)]},
            "end before start": {"rules": [_rule(startDate="2025-01-01", endDate="2024-01-01")]},
            "text too long": {"rules": [_rule(match={"details": "x" * 51})]},
            "direction not boolean": {"rules": [_rule(match={"isDeposit": "yes"})]},
            "same match twice": {"rules": [_rule(match={"type": "a"}), _rule(account="Bank Charges", match={"type": "a"})]},
            "wildcard with a text field": {"rules": [_rule(match={"wildcard": "%x%", "details": "y"})]},
        }
        for name, document in cases.items():
            with self.subTest(name):
                with self.assertRaises(ValueError):
                    parse_rules(document)

    def test_a_wildcard_rule_may_be_limited_by_fixed_fields(self) -> None:
        """The bank account, type and direction narrow a wildcard rule as they do a field rule."""
        rule = parse_rules({"rules": [_rule(match={"wildcard": "%x%", "type": "DEBIT", "bankAccount": "ANZ", "isDeposit": False})]})[0]
        self.assertEqual((rule.match["s_wildcard_field"], rule.match["s_type"], rule.is_deposit), ("%x%", "DEBIT", False))

    def test_a_rule_may_leave_the_cash_account_to_any_and_name_a_bank_account_type(self) -> None:
        """No cashAccount means any (the transaction's own bank account), and a rule can cover one type of account."""
        rule = parse_rules({"rules": [{"type": "expense", "account": "Other Expense", "match": {"bankAccountType": "credit"}}]})[0]
        self.assertEqual((rule.cash_account, rule.match["s_bank_account_type"]), (None, "credit"))

    def test_a_transfer_may_leave_the_account_to_the_system_account(self) -> None:
        """No account on a transfer means the Cash in Transit system account."""
        self.assertIsNone(parse_rules({"rules": [_rule(type="transfer-out", account=None)]})[0].account)


class InsertMissingRulesTests(unittest.TestCase):
    """Check that only rules the database did not already have are counted."""

    def test_counts_only_new_rules(self) -> None:
        """The function returns NULL for a rule that matches the same transactions as an existing one."""
        cursor = mock.Mock()
        cursor.fetchone.side_effect = [(7,), (None,), (8,)]
        rules = parse_rules({"rules": [_rule(match={"type": "a"}), _rule(match={"type": "b"}), _rule(match={"type": "c"})]})
        self.assertEqual(insert_missing_rules(cursor, rules), 2)
        params = cursor.execute.call_args_list[0].args[1]
        self.assertEqual((params["rule_type"], params["account"], params["s_type"], params["is_deposit"]),
                         ("expense", "Other Expense", "a", False))


class ExportTests(unittest.TestCase):
    """Check the rules.json that is written from the database, and the zip."""

    def _cursor(self, rows: list[tuple]) -> mock.Mock:
        """A cursor that answers the system account query, then the rules query."""
        columns = ["import_rule_id", "rule_type", "priority", "start_date", "end_date", "bank_account", "bank_account_type", "is_deposit",
                   "transaction_type", "other_party_bank_account_number", "details", "particulars", "code",
                   "reference", "ofx_name", "ofx_memo", "wildcard_field", "debit_account_1", "credit_account_1",
                   "debit_account_2", "credit_account_2"]
        cursor = mock.Mock()
        cursor.fetchone.return_value = ("Cash in Transit",)
        cursor.description = [(name,) for name in columns]
        cursor.fetchall.return_value = rows
        return cursor

    @staticmethod
    def _row(rule_type: str, debit: str, credit: str, **changes: object) -> tuple:
        values = {"import_rule_id": 1, "rule_type": rule_type, "priority": 0, "start_date": datetime.date(1900, 1, 1),
                  "end_date": datetime.date(2099, 12, 31), "bank_account": None, "bank_account_type": None, "is_deposit": None,
                  "transaction_type": None, "other_party_bank_account_number": None, "details": None,
                  "particulars": None, "code": None, "reference": None, "ofx_name": None, "ofx_memo": None,
                  "wildcard_field": None, "debit_account_1": debit, "credit_account_1": credit,
                  "debit_account_2": None, "credit_account_2": None}
        values.update(changes)
        return tuple(values.values())

    def test_rules_are_exported_in_the_file_format_and_load_again(self) -> None:
        """Defaults are left out, the cash side is found for each type, and the document passes the loader."""
        rows = [
            self._row("expense", "Groceries", "ANZ Cheque", priority=5, is_deposit=False, details="%COUNTDOWN%"),
            self._row("income", "ANZ Cheque", "Salary", is_deposit=True, bank_account="ANZ Cheque", transaction_type="DEP"),
            self._row("inter-account-transfer-out", "Cash in Transit", "ANZ Cheque", is_deposit=False, code="X"),
            self._row("inter-account-transfer-in", "ANZ Cheque", "My Transit", is_deposit=False,
                      start_date=datetime.date(2020, 1, 1)),
            self._row("asset-purchase", "Shares", "ANZ Cheque", is_deposit=False, details="SHARES"),
            self._row("loan-drawdown", "Dead Loan", "Old Loan", import_rule_id=9),
            self._row("expense", "Groceries", "ANZ Cheque", import_rule_id=10, debit_account_2="Extra"),
        ]
        document, skipped = export_rules(self._cursor(rows))
        self.assertEqual(len(skipped), 2)
        self.assertEqual(document["rules"][0],
                         {"type": "expense", "priority": 5, "cashAccount": "ANZ Cheque", "account": "Groceries",
                          "match": {"details": "%COUNTDOWN%"}})
        self.assertEqual(document["rules"][1]["match"], {"bankAccount": "ANZ Cheque", "type": "DEP"})
        self.assertNotIn("account", document["rules"][2])  # the system Cash in Transit account
        self.assertEqual(document["rules"][3]["account"], "My Transit")
        self.assertEqual(document["rules"][3]["startDate"], "2020-01-01")
        self.assertEqual(document["rules"][3]["match"], {"isDeposit": False})
        self.assertEqual(document["rules"][4]["match"], {"details": "SHARES"})  # a purchase is always a withdrawal
        self.assertEqual(len(parse_rules(document)), 5)


class ZipTests(unittest.TestCase):
    """Check the configuration zip."""

    def test_zip_holds_the_files_under_default_data(self) -> None:
        """Unzipping into the private folder puts the files in its accounts-setup folder."""
        content = build_zip({"rules.json": {"rules": []}, "dates.json": {"startDate": "2016-01-01", "endDate": "2050-01-01"}})
        archive = zipfile.ZipFile(io.BytesIO(content))
        self.assertEqual(sorted(archive.namelist()), ["README.txt", "accounts-setup/dates.json", "accounts-setup/rules.json"])
        self.assertEqual(json.loads(archive.read("accounts-setup/rules.json")), {"rules": []})

    def test_an_existing_zip_is_never_overwritten(self) -> None:
        """Exporting twice to the same file fails instead of replacing it."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.zip"
            write_zip(path, b"first")
            with self.assertRaises(FileExistsError):
                write_zip(path, b"second")
            self.assertEqual(path.read_bytes(), b"first")


class OtherDefaultDataFilesTests(unittest.TestCase):
    """Check the small accounts-setup files that replaced the SQL default data."""

    def test_system_accounts(self) -> None:
        """Only known roles are accepted, once each."""
        self.assertEqual(parse_system_accounts({"systemAccounts": [{"role": "cash_in_transit", "account": "Cash in Transit"}]})[0].account,
                         "Cash in Transit")
        for document in ({"systemAccounts": [{"role": "petty_cash", "account": "x"}]},
                         {"systemAccounts": [{"role": "cash_in_transit", "account": "x"}, {"role": "cash_in_transit", "account": "y"}]},
                         {"systemAccounts": [{"role": "cash_in_transit"}]}, {"systemAccounts": []}):
            with self.subTest(document=document), self.assertRaises(ValueError):
                parse_system_accounts(document)

    def test_dates(self) -> None:
        """The calendar needs a start and an end that is not before it."""
        self.assertEqual(parse_dates({"startDate": "2016-01-01", "endDate": "2050-01-01"}).start_date.year, 2016)
        for document in ([], {"startDate": "2016-01-01"}, {"startDate": "2050-01-01", "endDate": "2016-01-01"},
                         {"startDate": "soon", "endDate": "2050-01-01"}):
            with self.subTest(document=document), self.assertRaises(ValueError):
                parse_dates(document)


if __name__ == "__main__":
    unittest.main()
