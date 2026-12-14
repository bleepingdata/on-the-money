"""Verify that the API requires a session and CSRF token without a database."""

import importlib
import os
import secrets
import sys
import types
import unittest
from unittest import mock

import psycopg2.errors

from otm.web import help_topics, lookups, reports


class ApiAuthTests(unittest.TestCase):
    """Exercise login and protected routes with a mocked database connection.

    Attributes:
        app: Flask application under test.
        conn: Mocked PostgreSQL connection.

    Example:
        >>> # python -m unittest discover -s tests -p test_api_auth.py
    """

    @classmethod
    def setUpClass(cls) -> None:
        """Load the Flask module without private configuration or PostgreSQL.

        Args:
            None
        Returns:
            None
        Raises:
            ImportError: If API dependencies are unavailable.
        Example:
            >>> ApiAuthTests.setUpClass()
        """
        config = types.ModuleType('connection_strings')
        config.s_databasename = 'test'
        config.s_username = 'test'
        config.s_password = 'test'
        config.s_host = 'localhost'
        config.n_port = 5432
        with mock.patch.dict(sys.modules, {'connection_strings': config}), \
                mock.patch.dict(os.environ, {
                    'OTM_API_PASSWORD': 'test-password',
                    'OTM_API_SECRET_KEY': secrets.token_urlsafe(48),
                    'OTM_ENVIRONMENT_NAME': 'test_environment',
                }), mock.patch('psycopg2.connect') as connect:
            # patch.dict restores sys.modules on exit, so the app is imported fresh for every case
            sys.modules.pop('otm.web.app', None)
            module = importlib.import_module('otm.web.app')
            cls.module = module
            cls.app = module.app
            cls.conn = connect.return_value
        cls.app.config['TESTING'] = True

    def setUp(self) -> None:
        """Create a fresh browser session for each case.

        Args:
            None
        Returns:
            None
        Raises:
            None
        Example:
            >>> case.setUp()
        """
        self.client = self.app.test_client()
        self.conn.reset_mock()

    def login(self) -> str:
        """Log in and return the session's CSRF token.

        Args:
            None
        Returns:
            str: The CSRF token for the current browser session.
        Raises:
            AssertionError: If login fails.
        Example:
            >>> token = case.login()
        """
        response = self.client.post('/login', json={'password': 'test-password'})
        self.assertEqual(response.status_code, 200)
        return response.get_json()['csrf_token']

    def test_requires_login_on_all_financial_routes(self) -> None:
        """Reject reads and writes before any database access.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If an unauthenticated request reaches a route.
        Example:
            >>> case.test_requires_login_on_all_financial_routes()
        """
        for path in ('/rules/list', '/accounts/bank', '/accounts/books',
                     '/accounts/bank/balances'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 401)
        for method, path in (('put', '/summary/populate'),
                             ('post', '/rules/expense'), ('delete', '/rules/1')):
            with self.subTest(path=path):
                self.assertEqual(getattr(self.client, method)(path).status_code, 401)
        for path in ('/', '/rules', '/bank-accounts'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 302)
        self.conn.cursor.assert_not_called()

    def test_login_and_csrf_protect_mutations(self) -> None:
        """Allow reads after login but reject invalid CSRF headers.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If login, CSRF, or logout behavior differs.
        Example:
            >>> case.test_login_and_csrf_protect_mutations()
        """
        self.assertEqual(self.client.get('/login').status_code, 200)
        self.assertEqual(self.client.post('/login', json={'password': ''}).status_code, 401)
        self.assertEqual(self.client.post('/login', json={}).status_code, 400)
        token = self.login()
        for path in ('/', '/rules', '/bank-accounts'):
            with self.subTest(page=path):
                page = self.client.get(path)
                self.assertEqual(page.status_code, 200)
                self.assertIn(token.encode('ascii'), page.data)
                self.assertIn(b'name="csrf-token" content=', page.data)
        self.conn.cursor.return_value.fetchall.return_value = []
        self.assertEqual(self.client.get('/rules/list').status_code, 200)
        for method, path in (('put', '/summary/populate'),
                             ('post', '/rules/expense'), ('delete', '/rules/1'),
                             ('post', '/logout')):
            with self.subTest(path=path):
                self.assertEqual(getattr(self.client, method)(path).status_code, 403)
                self.assertEqual(getattr(self.client, method)(
                    path, headers={'X-CSRF-Token': 'wrong'}).status_code, 403)
        self.assertEqual(self.client.post('/logout', headers={
            'X-CSRF-Token': token}).status_code, 200)
        self.assertEqual(self.client.get('/rules/list').status_code, 401)

    def test_authenticated_pages_show_the_environment_name(self) -> None:
        """Display the configured environment label in the shared navigation.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If the authenticated page omits the environment label.
        Example:
            >>> case.test_authenticated_pages_show_the_environment_name()
        """
        self.login()
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Environment: test_environment', response.data)

    def test_environment_name_can_be_loaded_from_deployment_metadata(self) -> None:
        """Read the deployment label when no process override is set.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If the deployment label is not loaded.
        Example:
            >>> case.test_environment_name_can_be_loaded_from_deployment_metadata()
        """
        with mock.patch.dict(os.environ, {'OTM_ENVIRONMENT_NAME': ''}), \
                mock.patch('otm.web.app.Path.read_text', return_value='staging'):
            self.assertEqual(self.module._load_environment_name(), 'staging')

    def test_search_route_is_protected_and_validated(self) -> None:
        """Require login, render the page, and refuse bad searches before any database access.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If the search page or route behaves differently.
        Example:
            >>> case.test_search_route_is_protected_and_validated()
        """
        path = '/accounts/bank/transactions/search'
        self.assertEqual(self.client.get(path + '?q=a').status_code, 401)
        self.assertEqual(self.client.get('/transaction-search').status_code, 302)
        self.login()
        page = self.client.get('/transaction-search')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'Transaction Search', page.data)
        self.conn.reset_mock()
        for query in ('', '?q=%20', '?amount_min=10&amount_max=5', '?q=a&limit=501'):
            with self.subTest(query=query):
                self.assertEqual(self.client.get(path + query).status_code, 400)
        self.conn.cursor.assert_not_called()
        self.conn.cursor.return_value.fetchall.return_value = []
        response = self.client.get(path + '?q=countdown')
        self.assertEqual((response.status_code, response.get_json()), (200, []))

    def test_report_routes_are_protected_and_validated(self) -> None:
        """Reports need a login, bad periods are refused before the database, and the ledger links back to the report.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If a report route behaves differently.
        Example:
            >>> case.test_report_routes_are_protected_and_validated()
        """
        for path in ('/accounts/books/balances?to=2026-06-30', '/accounts/books/date-range',
                     '/accounts/books/net-worth-by-month?to=2026-06-30'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 401)
        report_pages = [f'/reports/{report.slug}' for report in reports.REPORTS]
        for path in report_pages:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 302)
        self.login()
        for path in report_pages:
            with self.subTest(path=path):
                page = self.client.get(path)
                self.assertEqual(page.status_code, 200)
                self.assertIn(b'Reports', page.data)
                self.assertEqual(b'reportYear' in page.data, path != '/reports/bank-accounts-summary')
        self.conn.reset_mock()
        for query in ('', '?to=30/06/2026', '?from=2026-07-01&to=2026-06-30'):
            with self.subTest(query=query):
                self.assertEqual(self.client.get('/accounts/books/balances' + query).status_code, 400)
        for query in ('', '?to=x', '?to=2026-06-30&months=0', '?to=2026-06-30&months=121', '?to=2026-06-30&months=abc',
                      '?to=2026-06-30&exclude_revaluations=maybe'):
            with self.subTest(trend_query=query):
                self.assertEqual(self.client.get('/accounts/books/net-worth-by-month' + query).status_code, 400)
        self.conn.cursor.assert_not_called()
        self.conn.cursor.return_value.fetchall.return_value = []
        response = self.client.get('/accounts/books/balances?to=2026-06-30')
        self.assertEqual((response.status_code, response.get_json()), (200, []))
        self.assertEqual(self.client.get('/accounts/books/net-worth-by-month?to=2026-06-30').get_json(), [])
        self.assertIn(b'netWorthChart', self.client.get('/reports/net-worth-trend').data)
        back = self.client.get('/chart-of-accounts/1?from=balance-sheet&period=2026-06')
        self.assertIn(b'href="/reports/balance-sheet?period=2026-06"', back.data)
        self.assertIn(b'Back to balance sheet', back.data)
        profit = self.client.get('/chart-of-accounts/1?from=profit-and-loss&period=2026-06&span=ytd')
        self.assertIn(b'href="/reports/profit-and-loss?period=2026-06&amp;span=ytd"', profit.data)
        bad_span = self.client.get('/chart-of-accounts/1?from=profit-and-loss&span=decade')
        self.assertIn(b'href="/reports/profit-and-loss"', bad_span.data)
        profit_page = self.client.get('/reports/profit-and-loss')
        self.assertIn(b'reportSpan', profit_page.data)
        self.assertNotIn(b'reportSpan', self.client.get('/reports/net-worth').data)
        unknown = self.client.get('/chart-of-accounts/1?from=nothing&period=bad')
        self.assertIn(b'Back to chart of accounts', unknown.data)

    def test_split_route_is_protected_and_validated(self) -> None:
        """Require login and CSRF, and refuse bad bodies before any database access.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If the split route is unprotected or reaches the database with a bad body.
        Example:
            >>> case.test_split_route_is_protected_and_validated()
        """
        path = '/accounts/bank/transactions/1/split'
        self.assertEqual(self.client.put(path).status_code, 401)
        token = self.login()
        self.assertEqual(self.client.put(path).status_code, 403)
        self.conn.reset_mock()
        headers = {'X-CSRF-Token': token}
        for body in ([], {}, {'lines': [{'account_id': 1, 'amount': 5}]},
                     {'lines': [{'account_id': 1, 'amount': 5}, {'account_id': 1, 'amount': 5}]}):
            with self.subTest(body=body):
                self.assertEqual(self.client.put(path, json=body, headers=headers).status_code, 400)
        self.conn.cursor.assert_not_called()

    def test_journal_and_asset_purchase_routes_are_protected_and_validated(self) -> None:
        """Require login and CSRF, render the pages, and refuse bad bodies before any database access.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If a journal or asset-purchase route behaves differently.
        Example:
            >>> case.test_journal_and_asset_purchase_routes_are_protected_and_validated()
        """
        for method, path in (('get', '/journal-entries/list'), ('post', '/journal-entries'),
                             ('delete', '/journal-entries/1'), ('post', '/rules/asset-purchase'),
                             ('post', '/rules/transfer-in'), ('post', '/rules/transfer-out')):
            with self.subTest(unauthenticated=path):
                self.assertEqual(getattr(self.client, method)(path).status_code, 401)
        for path in ('/journal-entries', '/rules/new', '/rules/new?kind=transfer-in', '/rules/suggestions'):
            with self.subTest(unauthenticated=path):
                self.assertEqual(self.client.get(path).status_code, 302)
        token = self.login()
        # One page adds every kind of rule; the kind in the query only picks where it starts, and an unknown one is expense
        for path, title in (('/journal-entries', b'Journal Entries'), ('/rules/new', b'Add Rule'),
                            ('/rules/new?kind=asset-purchase', b'Asset Purchase'), ('/rules/new?kind=income', b'Income Account'),
                            ('/rules/new?kind=transfer-in', b'Cash in Transit Account'),
                            ('/rules/new?kind=nonsense', b'Expense Account'), ('/rules/suggestions', b'Suggested Rules')):
            with self.subTest(page=path):
                page = self.client.get(path)
                self.assertEqual(page.status_code, 200)
                self.assertIn(title, page.data)
        for method, path in (('post', '/journal-entries'), ('delete', '/journal-entries/1'),
                             ('post', '/rules/asset-purchase'), ('post', '/rules/transfer-in'),
                             ('post', '/rules/transfer-out')):
            with self.subTest(no_csrf=path):
                self.assertEqual(getattr(self.client, method)(path).status_code, 403)
        headers = {'X-CSRF-Token': token}
        self.conn.reset_mock()
        self.assertEqual(self.client.post('/journal-entries', json={'memo': 'no lines'}, headers=headers).status_code, 400)
        self.assertEqual(self.client.post('/journal-entries', json=[], headers=headers).status_code, 400)
        self.assertEqual(self.client.get('/journal-entries/list?limit=0').status_code, 400)
        self.assertEqual(self.client.get('/journal-entries/list?offset=abc').status_code, 400)
        for path in ('/rules/asset-purchase', '/rules/transfer-in', '/rules/transfer-out'):
            self.assertEqual(self.client.post(path, json=[], headers=headers).status_code, 400)
        self.conn.cursor.assert_not_called()

    def test_transfer_rules_leave_the_transit_account_to_the_database_and_fix_the_direction(self) -> None:
        """Transfer rules save through bank.save_import_rule with their fixed direction, ignoring the body, and a blank
        transit account is sent as NULL so the database uses the Cash in Transit account chosen in Setup.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If the call names the wrong rule type, direction or transit account.
        Example:
            >>> case.test_transfer_rules_leave_the_transit_account_to_the_database_and_fix_the_direction()
        """
        token = self.login()
        for kind, rule_type, is_deposit in (('transfer-in', 'inter-account-transfer-in', True),
                                            ('transfer-out', 'inter-account-transfer-out', False)):
            with self.subTest(kind=kind):
                self.conn.reset_mock()
                response = self.client.post(f'/rules/{kind}', headers={'X-CSRF-Token': token},
                                            json={'s_cash_account': 'ANZ Mortgage', 's_cash_in_transit_account': '',
                                                  's_details': 'AP#1', 'b_is_deposit': not is_deposit})
                self.assertEqual(response.status_code, 200)
                statement, params = self.conn.cursor.return_value.execute.call_args.args
                self.assertIn('bank.save_import_rule', statement)
                self.assertEqual(params['s_import_rule_type'], rule_type)
                self.assertIs(params['b_is_deposit'], is_deposit)
                self.assertIsNone(params['s_account'])
                self.assertEqual(params['s_cash_account'], 'ANZ Mortgage')
                self.conn.commit.assert_called_once()

    def test_asset_purchase_rule_is_limited_to_withdrawals(self) -> None:
        """The rule is saved as an asset purchase for withdrawals, whatever b_is_deposit the body has.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If the call names the wrong rule type, account or direction.
        Example:
            >>> case.test_asset_purchase_rule_is_limited_to_withdrawals()
        """
        token = self.login()
        self.conn.reset_mock()
        response = self.client.post('/rules/asset-purchase', headers={'X-CSRF-Token': token},
                                    json={'s_purchased_asset_account': 'Shares', 's_cash_account': 'ANZ Cheque',
                                          's_details': 'SHARESIES', 'b_is_deposit': True})
        self.assertEqual(response.status_code, 200)
        statement, params = self.conn.cursor.return_value.execute.call_args.args
        self.assertIn('bank.save_import_rule', statement)
        self.assertEqual(params['s_import_rule_type'], 'asset-purchase')
        self.assertFalse(params['b_is_deposit'])
        self.assertEqual(params['s_account'], 'Shares')
        self.conn.commit.assert_called_once()

    def test_delete_rule_validates_the_choice_for_existing_transactions(self) -> None:
        """Bad choices are refused before the database; a good one is passed on, and a rule in use is a 409.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If a bad body reaches the database or the choice is passed on wrongly.
        Example:
            >>> case.test_delete_rule_validates_the_choice_for_existing_transactions()
        """
        token = self.login()
        headers = {'X-CSRF-Token': token}
        self.conn.reset_mock()
        for body in ([], {'existing_transactions': 'other'}, {'existing_transactions': 'account'},
                     {'existing_transactions': 'account', 'account_id': True},
                     {'existing_transactions': 'account', 'account_id': 0}):
            with self.subTest(body=body):
                self.assertEqual(self.client.delete('/rules/5', json=body, headers=headers).status_code, 400)
        self.conn.cursor.assert_not_called()

        execute = self.conn.cursor.return_value.execute
        for body, expected in ((None, (5, None, None)),
                               ({'existing_transactions': 'rules', 'account_id': 9}, (5, 'rules', None)),
                               ({'existing_transactions': 'account', 'account_id': 9}, (5, 'account', 9))):
            with self.subTest(body=body):
                execute.reset_mock()
                response = self.client.delete('/rules/5', json=body, headers=headers) if body else self.client.delete('/rules/5', headers=headers)
                self.assertEqual(response.status_code, 200)
                statement, params = execute.call_args.args
                self.assertIn('bank.delete_import_rule', statement)
                self.assertEqual(params, expected)

        self.addCleanup(setattr, execute, 'side_effect', None)
        execute.side_effect = psycopg2.errors.ObjectInUse('Rule 5 is used by 3 bank transactions')
        self.assertEqual(self.client.delete('/rules/5', headers=headers).status_code, 409)

    def test_update_rule_validates_and_replaces_the_rule(self) -> None:
        """PUT /rules/<id> refuses bad bodies, rules that cannot be edited and unknown rules, and keeps the dates.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If a bad request reaches bank.save_import_rule or a good one is passed on wrongly.
        Example:
            >>> case.test_update_rule_validates_and_replaces_the_rule()
        """
        token = self.login()
        headers = {'X-CSRF-Token': token}
        cursor = self.conn.cursor.return_value
        self.addCleanup(setattr, cursor, 'fetchone', cursor.fetchone)
        good = {'s_expense_account': 'Groceries', 's_cash_account': 'Cash', 'n_priority': 5, 's_details': '%COUNTDOWN%'}

        cursor.fetchone.side_effect = None
        cursor.fetchone.return_value = ('expense', False)
        for body in ([], {'s_cash_account': 'Cash'},
                     dict(good, n_priority=True), dict(good, n_priority='5'), dict(good, b_is_deposit='yes'),
                     dict(good, s_details='x' * 51), dict(good, d_start_date='yesterday')):
            with self.subTest(body=body):
                self.assertEqual(self.client.put('/rules/5', json=body, headers=headers).status_code, 400)
        self.assertEqual(self.client.put('/rules/5', headers=headers).status_code, 400)
        for statement in (call.args[0] for call in cursor.execute.call_args_list):
            self.assertNotIn('bank.save_import_rule', statement)

        cursor.fetchone.return_value = ('inter-account-mortgage-old', False)
        self.assertEqual(self.client.put('/rules/5', json=good, headers=headers).status_code, 400)
        cursor.fetchone.return_value = ('expense', True)  # posts to a second account
        self.assertEqual(self.client.put('/rules/5', json=good, headers=headers).status_code, 400)
        cursor.fetchone.return_value = None
        self.assertEqual(self.client.put('/rules/5', json=good, headers=headers).status_code, 404)

        import datetime
        cursor.execute.reset_mock()
        cursor.fetchone.side_effect = [('expense', False), (datetime.date(2020, 1, 1), datetime.date(2030, 1, 1))]
        response = self.client.put('/rules/5', json=good, headers=headers)
        self.assertEqual(response.status_code, 200)
        statement, params = cursor.execute.call_args.args
        self.assertIn('bank.save_import_rule', statement)
        self.assertEqual((params['rule_id'], params['rule_type'], params['account'], params['cash_account'],
                          params['priority'], params['is_deposit'], params['s_details']),
                         (5, 'expense', 'Groceries', 'Cash', 5, False, '%COUNTDOWN%'))
        self.assertEqual((params['start_date'], params['end_date']), (datetime.date(2020, 1, 1), datetime.date(2030, 1, 1)))

        # A blank transfer account is left to the Cash in Transit system account
        cursor.execute.reset_mock()
        cursor.fetchone.side_effect = [('inter-account-transfer-out', False), (datetime.date(2020, 1, 1), datetime.date(2030, 1, 1))]
        response = self.client.put('/rules/6', json={'s_cash_account': 'ANZ Cheque', 's_cash_in_transit_account': ''}, headers=headers)
        self.assertEqual(response.status_code, 200)
        params = cursor.execute.call_args.args[1]
        self.assertEqual((params['rule_type'], params['account'], params['is_deposit']),
                         ('inter-account-transfer-out', None, False))

    def test_edit_rule_page_and_export_routes(self) -> None:
        """The edit page needs an editable rule, and the configuration export is a protected zip download.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If a page or download is reachable without login or returns the wrong thing.
        Example:
            >>> case.test_edit_rule_page_and_export_routes()
        """
        self.assertEqual(self.client.put('/rules/1').status_code, 401)
        self.assertEqual(self.client.get('/config/export').status_code, 401)
        for path in ('/rules/1/edit', '/export-configuration'):
            self.assertEqual(self.client.get(path).status_code, 302)

        self.login()
        cursor = self.conn.cursor.return_value
        self.addCleanup(setattr, cursor, 'fetchone', cursor.fetchone)
        cursor.fetchone.side_effect = None
        cursor.fetchone.return_value = ('income', False)
        response = self.client.get('/rules/7/edit')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Edit Income Rule #7', response.data)
        cursor.fetchone.return_value = None
        self.assertEqual(self.client.get('/rules/7/edit').status_code, 404)
        self.assertEqual(self.client.get('/export-configuration').status_code, 200)

        with mock.patch('otm.web.app.export_configuration', return_value=({'rules.json': {'rules': []}}, [])):
            response = self.client.get('/config/export')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, 'application/zip')
        self.assertIn('attachment', response.headers['Content-Disposition'])
        import io
        import zipfile
        self.assertIn('accounts-setup/rules.json', zipfile.ZipFile(io.BytesIO(response.data)).namelist())

    def test_help_pages_require_login_and_every_topic_renders(self) -> None:
        """Help is static, but behind the same login; each listed topic must have a template.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If a help page is unprotected, missing or fails to render.
        Example:
            >>> case.test_help_pages_require_login_and_every_topic_renders()
        """
        topics = help_topics.TOPICS
        for path in ['/help'] + [f'/help/{topic.slug}' for topic in topics]:
            with self.subTest(unauthenticated=path):
                self.assertEqual(self.client.get(path).status_code, 302)
        self.login()
        index = self.client.get('/help')
        self.assertEqual(index.status_code, 200)
        for topic in topics:
            with self.subTest(topic=topic.slug):
                self.assertIn(f'/help/{topic.slug}'.encode(), index.data)
                page = self.client.get(f'/help/{topic.slug}')
                self.assertEqual(page.status_code, 200)
                self.assertIn(topic.title.encode(), page.data)
        self.assertEqual(self.client.get('/help/no-such-topic').status_code, 404)
        self.conn.cursor.assert_not_called()

    def test_read_requests_end_their_database_transaction(self) -> None:
        """Roll back after a read so the shared connection is never left idle in transaction.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If the connection is not rolled back after a request.
        Example:
            >>> case.test_read_requests_end_their_database_transaction()
        """
        self.login()
        self.conn.cursor.return_value.fetchall.return_value = []
        self.conn.rollback.reset_mock()
        self.assertEqual(self.client.get('/rules/list').status_code, 200)
        self.conn.rollback.assert_called()

    def test_login_rotates_session_token(self) -> None:
        """Invalidate a prior token when a new login replaces the session.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If the old token remains valid.
        Example:
            >>> case.test_login_rotates_session_token()
        """
        first = self.login()
        second = self.login()
        self.assertNotEqual(first, second)
        self.assertEqual(self.client.post('/logout', headers={
            'X-CSRF-Token': first}).status_code, 403)
        self.assertEqual(self.client.post('/logout', headers={
            'X-CSRF-Token': second}).status_code, 200)

    def test_lookup_requests_are_rejected_before_the_database(self) -> None:
        """Unknown tables, bad bodies and built-in deletes are refused without touching the database.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If an invalid request reaches the database or returns the wrong status.
        Example:
            >>> case.test_lookup_requests_are_rejected_before_the_database()
        """
        self.assertEqual(self.client.get('/lookups/gl-types').status_code, 302)
        headers = {'X-CSRF-Token': self.login()}
        self.assertEqual(self.client.get('/lookups/nope').status_code, 404)
        self.assertEqual(self.client.get('/lookups/nope/list').status_code, 404)
        for lookup in lookups.LOOKUP_TABLES.values():
            with self.subTest(page=lookup.slug):
                page = self.client.get(f'/lookups/{lookup.slug}')
                self.assertEqual(page.status_code, 200)
                self.assertIn(lookup.title.encode('ascii'), page.data)
        bad_bodies = ({}, {'name': 'x'}, {'name': '  ', 'description': 'd'},
                      {'name': 'x' * 51, 'description': 'd'}, {'name': 'x', 'description': 'y' * 51},
                      {'name': 1, 'description': 'd'})
        for method, path in (('post', '/lookups/gl-types'), ('put', '/lookups/gl-types/4')):
            for body in bad_bodies:
                with self.subTest(method=method, body=body):
                    self.assertEqual(getattr(self.client, method)(path, json=body, headers=headers).status_code, 400)
        for slug, row_id in (('gl-types', 1), ('gl-types', 3), ('ledger-account-types', 0), ('bank-account-types', 3),
                             ('import-rule-types', 9)):
            with self.subTest(slug=slug, row_id=row_id):
                self.assertEqual(self.client.delete(f'/lookups/{slug}/{row_id}', headers=headers).status_code, 409)
        self.conn.cursor.assert_not_called()

    def test_account_requests_are_rejected_before_the_database(self) -> None:
        """Account pages need a login, and invalid bodies are refused without touching the database.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If an invalid request reaches the database or returns the wrong status.
        Example:
            >>> case.test_account_requests_are_rejected_before_the_database()
        """
        pages = ('/chart-of-accounts/new', '/chart-of-accounts/1/edit', '/reports/balance-sheet',
                 '/bank-accounts', '/bank-accounts/new', '/bank-accounts/1/edit')
        for path in pages:
            with self.subTest(page=path):
                self.assertEqual(self.client.get(path).status_code, 302)
        for method, path in (('post', '/accounts/books'), ('put', '/accounts/books/1'), ('delete', '/accounts/books/1'),
                             ('post', '/accounts/bank'), ('put', '/accounts/bank/1')):
            with self.subTest(method=method, path=path):
                self.assertEqual(getattr(self.client, method)(path).status_code, 401)
        headers = {'X-CSRF-Token': self.login()}
        for path in pages:
            with self.subTest(page=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        for method, path in (('post', '/accounts/books'), ('put', '/accounts/books/1'),
                             ('post', '/accounts/bank'), ('put', '/accounts/bank/1')):
            for body in ({}, {'description': 'x'}, []):
                with self.subTest(method=method, path=path, body=body):
                    self.assertEqual(getattr(self.client, method)(path, json=body, headers=headers).status_code, 400)
        self.conn.cursor.assert_not_called()

    def test_missing_secrets_prevent_startup(self) -> None:
        """Refuse to start when either authentication secret is missing.

        Args:
            None
        Returns:
            None
        Raises:
            AssertionError: If startup continues without both secrets.
        Example:
            >>> case.test_missing_secrets_prevent_startup()
        """
        config = types.ModuleType('connection_strings')
        config.s_databasename = config.s_username = config.s_password = config.s_host = 'test'
        config.n_port = 5432
        for password, key in (('', secrets.token_urlsafe(48)), ('test-password', '')):
            with self.subTest(password_present=bool(password), key_present=bool(key)), \
                    mock.patch.dict(os.environ, {
                        'OTM_API_PASSWORD': password, 'OTM_API_SECRET_KEY': key
                    }), mock.patch.dict(sys.modules, {'connection_strings': config}), \
                    mock.patch('psycopg2.connect') as connect:
                sys.modules.pop('otm.web.app', None)
                with self.assertRaises(RuntimeError):
                    importlib.import_module('otm.web.app')
                connect.assert_not_called()


if __name__ == '__main__':
    unittest.main()
