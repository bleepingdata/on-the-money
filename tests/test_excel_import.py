"""Verify ANZ Excel parsing and the shared loader's transaction handling without a database."""

import io
import unittest
from unittest import mock

import pandas as pd

from otm.importing import excel


def _workbook(frame: pd.DataFrame) -> bytes:
    """Builds an .xlsx file with a 'Transactions' sheet."""
    buffer = io.BytesIO()
    frame.to_excel(buffer, sheet_name="Transactions", index=False)
    return buffer.getvalue()


class ParseAnzExcelTests(unittest.TestCase):
    """Check the rows handed to the staging table.

    Example:
        >>> # python -m unittest discover -s tests -p test_excel_import.py
    """

    def test_account_layout_rows_follow_the_staging_columns(self) -> None:
        """Missing columns and empty cells are None; amounts stay text."""
        data = _workbook(pd.DataFrame({
            "Transaction Date": ["2026-03-20"], "Processed Date": ["2026-03-21"], "Type": ["Visa Purchase"],
            "Details": ["Cafe"], "Amount": ["-21.36"], "Balance": [None],
        }))

        rows = excel.parse_anz_excel(data)

        self.assertEqual(len(rows), 1)
        row = dict(zip(excel._FILE_COLUMNS[False], rows[0]))
        self.assertEqual(row["Transaction Date"], "2026-03-20")
        self.assertEqual(row["Amount"], "-21.36")
        self.assertIsNone(row["Balance"])
        self.assertIsNone(row["Particulars"])

    def test_a_line_without_a_processed_date_refuses_the_whole_file(self) -> None:
        """Empty cells and blank text both count; the message names the sheet rows so the lines can be found."""
        for name, processed in (("empty", ["2026-03-21", None, "2026-03-22"]), ("blank", ["2026-03-21", "  ", "2026-03-22"])):
            with self.subTest(name):
                data = _workbook(pd.DataFrame({
                    "Transaction Date": ["2026-03-20", "2026-03-21", "2026-03-22"], "Processed Date": processed,
                    "Details": ["a", "b", "c"], "Amount": ["-1", "-2", "-3"]}))
                with self.assertRaisesRegex(ValueError, r"1 line\(s\).*sheet row 3.*Nothing was imported"):
                    excel.parse_anz_excel(data)

    def test_a_file_without_a_processed_date_column_is_refused(self) -> None:
        """Otherwise every line would import as unprocessed, with no ledger entries."""
        data = _workbook(pd.DataFrame({"Transaction Date": ["2026-03-20"], "Details": ["a"], "Amount": ["-1"]}))
        with self.assertRaisesRegex(ValueError, "no 'Processed Date' column"):
            excel.parse_anz_excel(data)

    def test_mortgage_layout_uses_its_own_columns(self) -> None:
        """The mortgage layout has a Date column and four file columns."""
        data = _workbook(pd.DataFrame({"Date": ["2026-03-20"], "Details": ["Interest"], "Amount": ["-5.00"],
                                       "Balance": ["-100.00"]}))

        rows = excel.parse_anz_excel(data, mortgage=True)

        self.assertEqual(rows, [("2026-03-20", "Interest", "-5.00", "-100.00")])

    def test_file_without_transactions_sheet_is_rejected(self) -> None:
        """A clear message rather than a pandas error."""
        buffer = io.BytesIO()
        pd.DataFrame({"a": [1]}).to_excel(buffer, sheet_name="Other", index=False)

        with self.assertRaisesRegex(ValueError, "Transactions"):
            excel.parse_anz_excel(buffer.getvalue())


class LoadAnzExcelTests(unittest.TestCase):
    """Check the load runs on the given connection and never commits itself."""

    def test_load_does_not_commit_and_runs_the_shared_post_import_steps(self) -> None:
        """The caller owns the transaction; the monthly summary is refreshed as for OFX."""
        connection = mock.MagicMock()
        cursor = connection.cursor.return_value
        cursor.fetchone.return_value = (7,)

        with mock.patch.object(excel, "execute_values") as insert:
            result = excel.load_anz_excel(connection, [("2026-03-20",) + (None,) * 11], "Account")

        self.assertEqual(result, 7)
        insert.assert_called_once()
        connection.commit.assert_not_called()
        statements = [call.args[0] for call in cursor.execute.call_args_list]
        self.assertTrue(statements[-1].startswith("select fact_tbl.populate_account_summary_by_month"))


if __name__ == "__main__":
    unittest.main()
