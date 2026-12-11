"""Verify importing one bank file into one existing bank account (format detection, the shared importer, the web
service and the command line) without a database."""

import hashlib
import io
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

import pandas as pd
import psycopg2

from otm.cli import build_parser, main
from otm.importing import bank_file
from otm.web import bank_import

_SAMPLES = Path(__file__).resolve().parents[1] / "template" / "config-sets" / "test-data" / "sample-bank-files"


def _workbook(columns: dict) -> bytes:
    """Builds an .xlsx file with a 'Transactions' sheet."""
    buffer = io.BytesIO()
    pd.DataFrame(columns).to_excel(buffer, sheet_name="Transactions", index=False)
    return buffer.getvalue()


def _connection(description: str | None = "Savings", counts: tuple = (3, date(2026, 1, 1), date(2026, 1, 31)),
                formats: tuple = ("ofx", "anz_excel", "anz_mortgage_excel")):
    """A mock connection whose cursor finds the account (or not) and the formats its bank is set up for, counts the
    imported rows and returns a record id."""
    connection = mock.MagicMock()
    cursor = connection.cursor.return_value
    if description is None:
        cursor.fetchone.side_effect = [None]
    else:
        cursor.fetchone.side_effect = [(description, "ACC-1"), ("ANZ", "cash", list(formats)), counts, (55,)]
    return connection


class DetectFormatTests(unittest.TestCase):
    """Check that the format comes from the file itself, never from a configured folder or format.

    Example:
        >>> # python -m unittest discover -s tests -p test_bank_file.py
    """

    def test_ofx_and_qfx_are_recognised_by_extension_in_any_case(self) -> None:
        """No content is needed for OFX."""
        for name in ("a.ofx", "B.OFX", "c.qfx"):
            with self.subTest(name):
                self.assertEqual(bank_file.detect_format(name, b""), "ofx")

    def test_excel_layout_comes_from_the_column_headers(self) -> None:
        """A Transaction Date column is the account layout; a Date column is the mortgage layout."""
        account = _workbook({"Transaction Date": ["2026-03-20"], "Details": ["Cafe"], "Amount": ["-1"]})
        mortgage = _workbook({"Date": ["2026-03-20"], "Details": ["Interest"], "Amount": ["-1"], "Balance": ["-9"]})
        self.assertEqual(bank_file.detect_format("a.xlsx", account), "anz_excel")
        self.assertEqual(bank_file.detect_format("m.xlsx", mortgage), "anz_mortgage_excel")

    def test_shipped_samples_are_recognised(self) -> None:
        """The sample files, named as they are after init-environment.ps1 drops the .sample suffix. Kiwibank's JSON
        sample is the one format with no parser yet."""
        for path in _SAMPLES.rglob("*.sample"):
            with self.subTest(path.name):
                name = path.name.removesuffix(".sample")
                if name.endswith(".json"):
                    with self.assertRaisesRegex(ValueError, "not supported yet"):
                        bank_file.detect_format(name, path.read_bytes())
                    continue
                expected = "ofx" if name.endswith(".ofx") else (
                    "anz_mortgage_excel" if "mortgage" in name else "anz_excel")
                self.assertEqual(bank_file.detect_format(name, path.read_bytes()), expected)

    def test_unsupported_or_unreadable_files_are_refused(self) -> None:
        """Each case gets a message naming the file."""
        other = _workbook({"Something": [1]})
        for name, data in (("notes.txt", b"x"), ("bad.xlsx", b"not a workbook"), ("other.xlsx", other)):
            with self.subTest(name), self.assertRaisesRegex(ValueError, name):
                bank_file.detect_format(name, data)


class ImportBankFileTests(unittest.TestCase):
    """Check the shared importer commits once on success and changes nothing on failure."""

    def test_ofx_is_loaded_into_the_named_account_and_committed(self) -> None:
        """The account's stored description is passed to the loader, and the counts come from the import."""
        connection = _connection()
        with mock.patch("otm.importing.ofx.parse_ofx", return_value="parsed") as parse, \
                mock.patch("otm.importing.ofx.load_ofx", return_value=9) as load:
            result = bank_file.import_bank_file(connection, "s.ofx", b"data", 4, overwrite=True)
        parse.assert_called_once_with(b"data")
        load.assert_called_once_with(connection, "parsed", "Savings", overwrite=True)
        self.assertEqual((result.import_identifier, result.transaction_count, result.file_format), (9, 3, "ofx"))
        self.assertEqual(result.first_date, date(2026, 1, 1))
        connection.commit.assert_called_once()

    def test_the_file_is_recorded_permanently_in_the_same_transaction(self) -> None:
        """The record holds the original bytes and what the import added, and is written before the commit."""
        connection = _connection()
        calls = []
        connection.commit.side_effect = lambda: calls.append("commit")
        connection.cursor.return_value.execute.side_effect = lambda sql, params=None: calls.append(sql[:30])
        with mock.patch("otm.importing.ofx.parse_ofx"), mock.patch("otm.importing.ofx.load_ofx", return_value=9):
            bank_file.import_bank_file(connection, "s.ofx", b"data", 4, overwrite=True)
        insert = [c for c in connection.cursor.return_value.execute.call_args_list
                  if c.args[0].startswith("insert into bank.import_file")][0]
        params = insert.args[1]
        self.assertEqual(params[:4], (9, 4, "s.ofx", "ofx"))
        self.assertEqual(params[4], 4)
        self.assertEqual(params[5], hashlib.sha256(b"data").hexdigest())
        self.assertEqual(bytes(params[6].adapted), b"data")
        self.assertEqual((params[7], params[10]), (3, True))
        self.assertTrue(calls.index("commit") > max(i for i, c in enumerate(calls) if c.startswith("insert into bank.impor")))

    def test_a_refused_file_is_not_recorded(self) -> None:
        """The record is only written after the load succeeds."""
        connection = _connection()
        with mock.patch("otm.importing.ofx.parse_ofx"), \
                mock.patch("otm.importing.ofx.load_ofx", side_effect=ValueError("duplicate")), \
                self.assertRaises(ValueError):
            bank_file.import_bank_file(connection, "s.ofx", b"data", 4)
        statements = [c.args[0] for c in connection.cursor.return_value.execute.call_args_list]
        self.assertFalse(any(s.startswith("insert into bank.import_file") for s in statements))

    def test_recorded_imports_can_be_listed_and_read_back(self) -> None:
        """The list leaves the content out; the file comes back as the bytes that were imported."""
        connection = mock.MagicMock()
        cursor = connection.cursor.return_value
        cursor.fetchone.return_value = (1,)
        cursor.fetchall.return_value = [(5, 4, "Savings", "s.ofx", "ofx", 4, "a" * 64, 3, date(2026, 1, 1),
                                         date(2026, 1, 31), False, datetime(2026, 2, 1, 9, 30, 5),
                                         datetime(2026, 2, 2, 10, 0, 0), "wrong account")]
        item = bank_file.list_imports(connection, 4, 10)[0]
        self.assertEqual((item["file_name"], item["first_date"], item["imported_at"], item["was_overwrite"]),
                         ("s.ofx", "2026-01-01", "2026-02-01T09:30:05", False))
        self.assertEqual((item["voided_at"], item["void_reason"]), ("2026-02-02T10:00:00", "wrong account"))
        self.assertNotIn("file_content", item)

        cursor.fetchone.return_value = ("s.ofx", memoryview(b"data"))
        self.assertEqual(bank_file.get_import_file(connection, 5), ("s.ofx", b"data"))
        cursor.fetchone.return_value = None
        with self.assertRaises(bank_file.ImportRecordNotFoundError):
            bank_file.get_import_file(connection, 6)
        with self.assertRaises(bank_file.BankAccountNotFoundError):
            bank_file.list_imports(connection, 99)

    def test_a_preview_is_not_committed_and_shows_the_account_ids_and_earlier_imports(self) -> None:
        """commit=False leaves the transaction to the caller; the result carries what the person needs to check."""
        connection = _connection()
        earlier = [{"import_file_id": 2, "bank_account": "Cheque", "file_name": "s.ofx", "imported_at": "2026-01-02T08:00:00"}]
        parsed = mock.Mock(account_id="XXXX1234")
        with mock.patch("otm.importing.ofx.parse_ofx", return_value=parsed), \
                mock.patch("otm.importing.ofx.load_ofx", return_value=9), \
                mock.patch.object(bank_file, "find_same_file", return_value=earlier):
            result = bank_file.import_bank_file(connection, "s.ofx", b"data", 4, commit=False)
        connection.commit.assert_not_called()
        self.assertTrue(result.is_preview)
        self.assertIsNone(result.import_file_id)
        self.assertEqual((result.file_account_id, result.account_external_id), ("XXXX1234", "ACC-1"))
        self.assertEqual(result.same_file_imports, earlier)

    def test_a_failed_preview_file_only_undoes_itself(self) -> None:
        """Earlier files of the same uncommitted batch stay, so the preview shows their effect on later files."""
        connection = _connection()
        with mock.patch("otm.importing.ofx.parse_ofx"), \
                mock.patch("otm.importing.ofx.load_ofx", side_effect=ValueError("duplicate")), \
                self.assertRaises(ValueError):
            bank_file.import_bank_file(connection, "s.ofx", b"data", 4, commit=False)
        statements = [c.args[0] for c in connection.cursor.return_value.execute.call_args_list]
        self.assertIn("rollback to savepoint bank_file_import", statements)
        connection.rollback.assert_not_called()

    def test_short_files_show_all_their_lines_and_long_ones_the_oldest_and_newest(self) -> None:
        """Three oldest and three newest, so the date range and the amounts can be eyeballed."""
        def lines(count):
            cursor = mock.MagicMock()
            cursor.fetchall.side_effect = lambda: [(date(2026, 1, 1), 5, "x")] * 3
            return bank_file._sample_lines(cursor, 1, 1, count)
        self.assertEqual((len(lines(4)[0]), lines(4)[1]), (3, []))
        first, last = lines(40)
        self.assertEqual((len(first), len(last)), (3, 3))

    def test_void_reports_what_it_deleted_and_a_dry_run_changes_nothing(self) -> None:
        """Counts come from bank.void_bank_import; a dry run rolls back, a real void commits."""
        connection = mock.MagicMock()
        connection.cursor.return_value.fetchone.return_value = (8, 8, 1, 2, 0)
        effect = bank_file.void_import(connection, 5, "wrong account", dry_run=True)
        self.assertEqual((effect["transactions"], effect["gl_rows"], effect["manual_links"], effect["was_dry_run"]),
                         (8, 8, 2, True))
        connection.commit.assert_not_called()
        bank_file.void_import(connection, 5, "wrong account")
        connection.commit.assert_called_once()

    def test_void_maps_database_refusals_to_exceptions(self) -> None:
        """No such import is a lookup error; a missing reason or an already voided import is a value error."""
        for error, expected in ((psycopg2.errors.NoDataFound("x"), bank_file.ImportRecordNotFoundError),
                                (psycopg2.errors.InvalidParameterValue("x"), ValueError)):
            connection = mock.MagicMock()
            connection.cursor.return_value.execute.side_effect = error
            with self.subTest(expected.__name__), self.assertRaises(expected):
                bank_file.void_import(connection, 5, "r")
            connection.rollback.assert_called()

    def test_mortgage_excel_uses_the_mortgage_layout(self) -> None:
        """The layout found in the file decides which loader runs."""
        connection = _connection("Mortgage")
        data = _workbook({"Date": ["2026-03-20"], "Details": ["Interest"], "Amount": ["-5"], "Balance": ["-9"]})
        with mock.patch("otm.importing.excel.load_anz_excel", return_value=2) as load:
            bank_file.import_bank_file(connection, "m.xlsx", data, 1)
        self.assertTrue(load.call_args.kwargs["mortgage"])

    def test_a_format_the_bank_is_not_set_up_for_is_refused_before_anything_is_loaded(self) -> None:
        """A bank's formats are linked per account type, so an OFX file for an account type without that link is refused."""
        connection = _connection(formats=("anz_excel",))
        with mock.patch("otm.importing.ofx.load_ofx") as load, \
                self.assertRaisesRegex(ValueError, r"OFX / QFX file, which is not set up for ANZ cash accounts.*ANZ Excel"):
            bank_file.import_bank_file(connection, "s.ofx", b"data", 4)
        load.assert_not_called()
        connection.commit.assert_not_called()
        connection.rollback.assert_called()

    def test_unknown_account_is_reported_before_anything_is_loaded(self) -> None:
        """A missing account is not a file problem."""
        connection = _connection(None)
        with mock.patch("otm.importing.ofx.load_ofx") as load, self.assertRaises(bank_file.BankAccountNotFoundError):
            bank_file.import_bank_file(connection, "s.ofx", b"data", 99)
        load.assert_not_called()
        connection.commit.assert_not_called()

    def test_a_failed_load_is_rolled_back(self) -> None:
        """Duplicate refusals and database errors leave nothing behind."""
        connection = _connection()
        with mock.patch("otm.importing.ofx.parse_ofx"), \
                mock.patch("otm.importing.ofx.load_ofx", side_effect=ValueError("duplicate")), \
                self.assertRaises(ValueError):
            bank_file.import_bank_file(connection, "s.ofx", b"data", 4)
        connection.rollback.assert_called()
        connection.commit.assert_not_called()

    def test_find_bank_account_ignores_case_and_lists_the_accounts_otherwise(self) -> None:
        """The CLI takes a description as typed."""
        connection = mock.MagicMock()
        connection.cursor.return_value.fetchall.return_value = [(1, "Cheque"), (2, "ANZ Credit Card")]
        self.assertEqual(bank_file.find_bank_account(connection, "anz credit card"), (2, "ANZ Credit Card"))
        with self.assertRaisesRegex(bank_file.BankAccountNotFoundError, "Cheque, ANZ Credit Card"):
            bank_file.find_bank_account(connection, "nope")


class WebImportTests(unittest.TestCase):
    """Check the browser upload imports files in name order and stops at the first failure."""

    def _result(self, name: str) -> bank_file.ImportResult:
        return bank_file.ImportResult(name, "ofx", 1, 2, date(2026, 1, 1), date(2026, 1, 2))

    def test_files_are_imported_in_name_order_and_the_rest_skipped_after_a_failure(self) -> None:
        """Later statements may depend on earlier ones, so nothing runs after a failure."""
        connection = mock.MagicMock()
        connection.cursor.return_value.fetchone.return_value = (1,)

        def fake_import(_connection, name, data, bank_account_id, overwrite=False, commit=True):
            if name == "2026-02.ofx":
                raise ValueError("already imported")
            return self._result(name)

        files = [("2026-03.ofx", b"c"), ("2026-02.ofx", b"b"), ("2026-01.ofx", b"a")]
        with mock.patch.object(bank_import, "import_bank_file", side_effect=fake_import):
            results = bank_import.import_files(lambda: connection, 5, files, False)

        self.assertEqual([(r["file_name"], r["status"]) for r in results],
                         [("2026-01.ofx", "imported"), ("2026-02.ofx", "failed"), ("2026-03.ofx", "skipped")])
        self.assertEqual(results[1]["message"], "already imported")
        self.assertEqual(results[0]["first_date"], "2026-01-01")
        connection.close.assert_called_once()

    def test_a_preview_goes_through_the_import_uncommitted_and_is_rolled_back(self) -> None:
        """Nothing of a preview is kept, and its results say 'previewed'."""
        connection = mock.MagicMock()
        connection.cursor.return_value.fetchone.return_value = (1,)
        result = bank_file.ImportResult("a.ofx", "ofx", 1, 2, date(2026, 1, 1), date(2026, 1, 2), None, True, "X1", "Y1",
                                        [{"date": "2026-01-01", "amount": "-1", "description": "d"}], [], [])
        with mock.patch.object(bank_import, "import_bank_file", return_value=result) as run:
            results = bank_import.import_files(lambda: connection, 5, [("a.ofx", b"")], False, preview=True)
        self.assertFalse(run.call_args.kwargs["commit"])
        self.assertEqual((results[0]["status"], results[0]["file_account_id"], results[0]["account_external_id"]),
                         ("previewed", "X1", "Y1"))
        self.assertEqual(results[0]["first_lines"][0]["description"], "d")
        connection.rollback.assert_called()
        connection.commit.assert_not_called()

    def test_database_errors_are_reported_per_file(self) -> None:
        """A database failure is a failed file, not an HTTP error."""
        connection = mock.MagicMock()
        connection.cursor.return_value.fetchone.return_value = (1,)
        with mock.patch.object(bank_import, "import_bank_file", side_effect=psycopg2.DatabaseError("boom")):
            results = bank_import.import_files(lambda: connection, 5, [("a.ofx", b"")], False)
        self.assertEqual((results[0]["status"], results[0]["message"]), ("failed", "Database error: boom"))

    def test_unknown_bank_account_is_an_error_and_the_connection_is_closed(self) -> None:
        """Nothing is attempted for an account that does not exist."""
        connection = mock.MagicMock()
        connection.cursor.return_value.fetchone.return_value = None
        with self.assertRaises(bank_file.BankAccountNotFoundError):
            bank_import.import_files(lambda: connection, 99, [("a.ofx", b"")], False)
        connection.close.assert_called_once()


class CliTests(unittest.TestCase):
    """Check the command takes exactly one account and one file."""

    def test_account_and_file_are_both_required(self) -> None:
        """No folder scan and no all-accounts run any more."""
        parser = build_parser()
        for argv in (["import", "-e", "e"], ["import", "-e", "e", "-a", "A"], ["import", "-e", "e", "-f", "f.ofx"]):
            with self.subTest(argv), mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                parser.parse_args(argv)
        args = parser.parse_args(["import", "-e", "e", "-a", "A", "-f", "f.ofx", "--overwrite"])
        self.assertEqual((args.account, args.file, args.overwrite), ("A", "f.ofx", True))

    def test_import_history_takes_an_optional_account(self) -> None:
        """The history of every account, or of one."""
        args = build_parser().parse_args(["import-history", "-e", "e"])
        self.assertEqual((args.account, args.limit), (None, 50))
        args = build_parser().parse_args(["import-history", "-e", "e", "-a", "A", "-n", "5"])
        self.assertEqual((args.account, args.limit), ("A", 5))

    def test_preview_and_void_options(self) -> None:
        """--preview on both commands; void needs an id and a reason."""
        args = build_parser().parse_args(["import", "-e", "e", "-a", "A", "-f", "f.ofx", "--preview"])
        self.assertTrue(args.preview)
        args = build_parser().parse_args(["void-import", "-e", "e", "--id", "7", "--reason", "wrong account"])
        self.assertEqual((args.import_id, args.reason, args.preview), (7, "wrong account", False))
        for argv in (["void-import", "-e", "e", "--id", "7"], ["void-import", "-e", "e", "--reason", "r"]):
            with self.subTest(argv), mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                build_parser().parse_args(argv)

    def test_a_preview_rolls_back_and_nothing_is_committed(self) -> None:
        """The command shows the result but leaves the database as it was."""
        with mock.patch("otm.cli.load_environment"), mock.patch("otm.cli.ensure_password"), \
                mock.patch("otm.cli.open_connection") as open_connection, \
                mock.patch("otm.importing.bank_file.find_bank_account", return_value=(7, "Savings")), \
                mock.patch("otm.importing.bank_file.import_bank_file",
                           return_value=bank_file.ImportResult("f.ofx", "ofx", 1, 2, None, None, None, True)) as run:
            import tempfile
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "f.ofx"
                path.write_bytes(b"data")
                code = main(["import", "-e", "e", "-a", "Savings", "-f", str(path), "--preview"])
        self.assertEqual(code, 0)
        self.assertFalse(run.call_args.kwargs["commit"])
        open_connection.return_value.rollback.assert_called()

    def test_void_import_command(self) -> None:
        """The id and reason go to the shared function; a refusal is a failure exit code."""
        with mock.patch("otm.cli.load_environment"), mock.patch("otm.cli.ensure_password"), \
                mock.patch("otm.cli.open_connection"), \
                mock.patch("otm.importing.bank_file.void_import",
                           return_value={"transactions": 3, "gl_rows": 3, "splits": 0, "manual_links": 0,
                                         "transfer_links": 0, "was_dry_run": False}) as void:
            self.assertEqual(main(["void-import", "-e", "e", "--id", "7", "--reason", "wrong"]), 0)
            self.assertEqual(void.call_args.args[1:3], (7, "wrong"))
            void.side_effect = ValueError("already voided")
            self.assertEqual(main(["void-import", "-e", "e", "--id", "7", "--reason", "wrong"]), 1)

    def test_a_missing_file_is_an_argument_error(self) -> None:
        """The file is checked before the database is opened."""
        with mock.patch("otm.cli.load_environment"), mock.patch("otm.cli.open_connection") as open_connection, \
                mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            main(["import", "-e", "e", "-a", "A", "-f", "does-not-exist.ofx"])
        open_connection.assert_not_called()

    def test_import_reads_the_file_and_leaves_it_in_place(self) -> None:
        """The file is imported by path into the named account and not moved."""
        with mock.patch("otm.cli.load_environment"), mock.patch("otm.cli.ensure_password"), \
                mock.patch("otm.cli.open_connection") as open_connection, \
                mock.patch("otm.importing.bank_file.find_bank_account", return_value=(7, "Savings")), \
                mock.patch("otm.importing.bank_file.import_bank_file",
                           return_value=bank_file.ImportResult("f.ofx", "ofx", 1, 2, None, None)) as run:
            import tempfile
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "f.ofx"
                path.write_bytes(b"data")
                code = main(["import", "-e", "e", "-a", "savings", "-f", str(path)])
                self.assertTrue(path.exists())
        self.assertEqual(code, 0)
        self.assertEqual(run.call_args.args[1:4], ("f.ofx", b"data", 7))
        open_connection.return_value.close.assert_called_once()

    def test_a_refused_file_exits_with_failure(self) -> None:
        """A duplicate file gives a non-zero exit code for scripts."""
        with mock.patch("otm.cli.load_environment"), mock.patch("otm.cli.ensure_password"), \
                mock.patch("otm.cli.open_connection"), \
                mock.patch("otm.importing.bank_file.find_bank_account", return_value=(7, "Savings")), \
                mock.patch("otm.importing.bank_file.import_bank_file", side_effect=ValueError("duplicate")):
            import tempfile
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "f.ofx"
                path.write_bytes(b"data")
                self.assertEqual(main(["import", "-e", "e", "-a", "Savings", "-f", str(path)]), 1)


if __name__ == "__main__":
    unittest.main()
