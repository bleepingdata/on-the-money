"""Verify the links between a bank, a kind of bank account and a file format (start-up file and web service) without a database."""

import unittest
from unittest import mock

import psycopg2.errors

from otm.config.bank_formats_config import insert_missing_bank_file_formats, parse_bank_file_formats
from otm.web import bank_formats
from otm.web.lookups import LookupConflictError, LookupNotFoundError


class ParseBankFileFormatsTests(unittest.TestCase):
    """Check the validation of bank-file-formats.json.

    Example:
        >>> # python -m unittest discover -s tests -p test_bank_formats.py
    """

    def test_a_bank_can_have_different_formats_per_account_type(self) -> None:
        """The same format may be linked for several account types, and several formats for one type."""
        links = parse_bank_file_formats({"bankFileFormats": [
            {"bank": "anz", "accountType": "cash", "fileFormat": "ofx"},
            {"bank": "anz", "accountType": "cash", "fileFormat": "anz_excel"},
            {"bank": "anz", "accountType": "debt", "fileFormat": "anz_mortgage_excel"}]})
        self.assertEqual([(l.account_type, l.file_format) for l in links],
                         [("cash", "ofx"), ("cash", "anz_excel"), ("debt", "anz_mortgage_excel")])

    def test_invalid_documents_are_rejected(self) -> None:
        """Unknown account types and formats (JSON has no parser yet), duplicates and an empty list are refused."""
        good = {"bank": "anz", "accountType": "cash", "fileFormat": "ofx"}
        for name, data in {
            "empty": {"bankFileFormats": []},
            "unknown type": {"bankFileFormats": [{**good, "accountType": "savings"}]},
            "json not supported": {"bankFileFormats": [{**good, "fileFormat": "json"}]},
            "missing bank": {"bankFileFormats": [{**good, "bank": ""}]},
            "duplicate": {"bankFileFormats": [good, good]},
        }.items():
            with self.subTest(name), self.assertRaises(ValueError):
                parse_bank_file_formats(data)

    def test_seeding_adds_links_and_names_an_unknown_bank(self) -> None:
        """Banks and account types are resolved to ids; an unknown bank is a clear error."""
        cursor = mock.MagicMock()
        cursor.fetchall.side_effect = [[("anz", 1)], [("cash", 1)]]
        cursor.rowcount = 1
        links = parse_bank_file_formats({"bankFileFormats": [{"bank": "anz", "accountType": "cash", "fileFormat": "ofx"}]})
        self.assertEqual(insert_missing_bank_file_formats(cursor, links), 1)
        cursor.fetchall.side_effect = [[("anz", 1)], [("cash", 1)]]
        links = parse_bank_file_formats({"bankFileFormats": [{"bank": "nope", "accountType": "cash", "fileFormat": "ofx"}]})
        with self.assertRaisesRegex(ValueError, "unknown bank 'nope'"):
            insert_missing_bank_file_formats(cursor, links)


class WebServiceTests(unittest.TestCase):
    """Check adding and removing links maps database outcomes to the right exceptions."""

    def setUp(self) -> None:
        self.conn = mock.MagicMock()
        self.cursor = self.conn.cursor.return_value

    def test_invalid_bodies_are_rejected_before_the_database(self) -> None:
        """Ids must be whole numbers and the format a known code."""
        for data in (5, {"bank_id": "1", "bank_account_type_id": 1, "file_format": "ofx"},
                     {"bank_id": 1, "bank_account_type_id": 1, "file_format": "json"}):
            with self.subTest(data), self.assertRaises(ValueError):
                bank_formats.add_link(self.conn, data)
        self.conn.cursor.assert_not_called()

    def test_add_reports_duplicates_and_unknown_ids(self) -> None:
        """A repeated link is a conflict; a missing bank or account type is not found; nothing is committed."""
        body = {"bank_id": 2, "bank_account_type_id": 1, "file_format": "ofx"}
        for error, expected in ((psycopg2.errors.UniqueViolation("x"), LookupConflictError),
                                (psycopg2.errors.ForeignKeyViolation("x"), LookupNotFoundError)):
            self.cursor.execute.side_effect = error
            with self.subTest(expected.__name__), self.assertRaises(expected):
                bank_formats.add_link(self.conn, body)
        self.conn.commit.assert_not_called()

    def test_delete_reports_a_missing_link(self) -> None:
        """Deleting a link that is not there is not found; deleting one commits."""
        self.cursor.rowcount = 0
        with self.assertRaises(LookupNotFoundError):
            bank_formats.delete_link(self.conn, 2, 1, "ofx")
        self.cursor.rowcount = 1
        bank_formats.delete_link(self.conn, 2, 1, "ofx")
        self.conn.commit.assert_called_once()


if __name__ == "__main__":
    unittest.main()
