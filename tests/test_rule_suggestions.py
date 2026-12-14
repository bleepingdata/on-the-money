"""Verify the suggested import rules module without a database."""
import unittest
from unittest import mock

import psycopg2.errors

from otm.web import rule_suggestions


def _conn(rows=None, fetchone=None) -> mock.Mock:
    """A connection whose cursor returns the given rows (or single row)."""
    conn = mock.Mock()
    cursor = conn.cursor.return_value
    cursor.fetchall.return_value = rows or []
    cursor.fetchone.return_value = fetchone
    return conn


class ListSuggestionsTests(unittest.TestCase):
    """Check the query parameters and the shape of a suggestion."""

    def test_defaults_and_row_shape(self) -> None:
        """No parameters means 3 transactions and 50 suggestions; a row becomes a dict."""
        row = ("countdown", "expense", 7, "Groceries", "type", None, "cash", 4, 12, "countdown kilbirnie | countdown petone")
        conn = _conn(rows=[row])
        suggestions = rule_suggestions.list_suggestions(conn, {})
        self.assertEqual(conn.cursor.return_value.execute.call_args.args[1], (3, 50))
        self.assertEqual((suggestions[0]["pattern"], suggestions[0]["scope"], suggestions[0]["bank_account_type"],
                          suggestions[0]["support"], suggestions[0]["new_matches"]), ("countdown", "type", "cash", 4, 12))

    def test_bad_numbers_are_rejected(self) -> None:
        """A parameter that is not a number is a ValueError, which the route turns into a 400."""
        for args in ({"min_support": "x"}, {"limit": "1.5"}):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    rule_suggestions.list_suggestions(_conn(), args)

    def test_the_functions_range_error_becomes_a_value_error(self) -> None:
        """A value the stored function refuses is reported as invalid input, not a server error."""
        conn = _conn()
        error = psycopg2.errors.RaiseException("n_limit must be between 1 and 200")
        conn.cursor.return_value.execute.side_effect = error
        with mock.patch.object(psycopg2.errors.RaiseException, "diag", create=True, new=mock.Mock(message_primary="n_limit must be between 1 and 200")):
            with self.assertRaises(ValueError):
                rule_suggestions.list_suggestions(conn, {"limit": "500"})


class AcceptRejectTests(unittest.TestCase):
    """Check what accepting and rejecting send to the database."""

    GOOD = {"pattern": "countdown", "kind": "expense", "account": "Groceries", "scope": "type", "bank_account_type": "cash"}

    def test_accept_makes_a_low_priority_wildcard_rule_with_any_cash_account(self) -> None:
        """The rule is a withdrawals rule at priority -100 on the %pattern%, limited by the scope, with no cash account."""
        conn = _conn(fetchone=(42,))
        result = rule_suggestions.accept_suggestion(conn, dict(self.GOOD))
        params = conn.cursor.return_value.execute.call_args.args[1]
        self.assertEqual((params["wildcard"], params["priority"], params["is_deposit"], params["rule_type"],
                          params["bank_account"], params["bank_account_type"]),
                         ("%countdown%", -100, False, "expense", None, "cash"))
        self.assertTrue(result["created"])
        conn.commit.assert_called_once()

    def test_an_existing_rule_is_not_added_again(self) -> None:
        """insert_missing_import_rule returns NULL for a rule that exists, and the response says so."""
        result = rule_suggestions.accept_suggestion(_conn(fetchone=(None,)), dict(self.GOOD))
        self.assertFalse(result["created"])

    def test_accept_can_run_the_rules(self) -> None:
        """run_rules reposts transactions and reports how many."""
        conn = _conn()
        conn.cursor.return_value.fetchone.side_effect = [(42,), (17,)]
        result = rule_suggestions.accept_suggestion(conn, dict(self.GOOD, run_rules=True))
        self.assertEqual(result["count"], 17)

    def test_invalid_accept_bodies_are_rejected(self) -> None:
        """Every missing or wrong field is a ValueError before the database is touched."""
        cases = {
            "not an object": [],
            "no pattern": {**self.GOOD, "pattern": ""},
            "pattern too long": {**self.GOOD, "pattern": "x" * 49},
            "transfer kind": {**self.GOOD, "kind": "transfer-in"},
            "no account": {**self.GOOD, "account": None},
            "bad scope": {**self.GOOD, "scope": "everything"},
            "account scope without account": {**self.GOOD, "scope": "account"},
            "run_rules not boolean": {**self.GOOD, "run_rules": "yes"},
        }
        for name, body in cases.items():
            with self.subTest(name):
                conn = _conn()
                with self.assertRaises(ValueError):
                    rule_suggestions.accept_suggestion(conn, body)
                conn.cursor.assert_not_called()

    def test_reject_remembers_the_pattern_and_refuses_an_unknown_account(self) -> None:
        """A rejected pattern is stored for the account; an account that does not exist is not found."""
        conn = _conn(fetchone=(1,))
        self.assertEqual(rule_suggestions.reject_suggestion(conn, {"pattern": "mobile", "account": "Groceries"})["message"],
                         "Suggestion rejected")
        conn = _conn()
        conn.cursor.return_value.fetchone.side_effect = [None, None]
        with self.assertRaises(rule_suggestions.SuggestionAccountNotFoundError):
            rule_suggestions.reject_suggestion(conn, {"pattern": "mobile", "account": "Nope"})
        with self.assertRaises(ValueError):
            rule_suggestions.reject_suggestion(_conn(), [])


if __name__ == "__main__":
    unittest.main()
