"""
Module: otm.web.app
Purpose: The Flask application: pages and JSON API for bank balances, import rules and summary calculations.
Run it with ``python -m otm serve`` (see README.md); it needs connection_strings.py and the OTM_API_* variables.
"""
import calendar
import hashlib
import hmac
import io
import logging
import os
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

from flask import Flask, request, jsonify, render_template, Response, redirect, send_file, session, url_for, make_response
import psycopg2
import psycopg2.errors
# connection_strings.py is git-ignored to protect credentials; must define all five variables below
from connection_strings import s_databasename, s_username, s_password, s_host, n_port
from otm.config import bank_config
from otm.config.rules_config import DEFAULT_IS_DEPOSIT, KIND_TO_TYPE
from otm.config.export import build_zip, export_configuration
from otm.importing import bank_file
from otm.importing.bank_file import BankAccountNotFoundError, ImportRecordNotFoundError
from otm.web import accounts, bank_formats, bank_import, bank_transactions, help_topics, journal, lookups, reports, rule_suggestions, rules, summary, system_accounts

logger = logging.getLogger(__name__)


def _load_environment_name() -> Optional[str]:
    """
    Loads the environment label from the process or deployment metadata.

    Args:
        None

    Returns:
        The configured environment name, or None when running without a deployment label.

    Raises:
        OSError: If deployment metadata exists but cannot be read.

    Example:
        >>> # Set OTM_ENVIRONMENT_NAME or deploy with deploy.ps1 to provide the label.
    """
    environment_name = os.environ.get('OTM_ENVIRONMENT_NAME', '').strip()
    if environment_name:
        return environment_name

    metadata_path = Path(__file__).with_name('environment-name.txt')
    try:
        return metadata_path.read_text(encoding='utf-8').strip() or None
    except FileNotFoundError:
        return None
    except OSError as error:
        logger.error("Could not read environment name from %s: %s", metadata_path, error, exc_info=True)
        raise


# Without a recorded environment name (not deployed by deploy.ps1) the database name still identifies the target
environment_name = _load_environment_name() or s_databasename
app = Flask(__name__)
MAX_UPLOAD_MB = 50  # all files of one import request together
api_password = os.environ.get('OTM_API_PASSWORD')
secret_key = os.environ.get('OTM_API_SECRET_KEY')
if not api_password or not secret_key or len(secret_key) < 32:
    raise RuntimeError('Set OTM_API_PASSWORD and OTM_API_SECRET_KEY (at least 32 characters) before starting the API')
app.config.update(
    SECRET_KEY=secret_key,
    MAX_CONTENT_LENGTH=MAX_UPLOAD_MB * 1024 * 1024,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=os.environ.get('OTM_API_SECURE_COOKIE') == 'true',
)

# Establish the database connection globally for the app usage
conn = None
try:
    conn = psycopg2.connect(database=s_databasename, user=s_username, password=s_password, host=s_host, port=n_port)
except (Exception, psycopg2.Error) as error:
    logger.critical("Error while connecting to PostgreSQL: %s", error)


@app.before_request
def ensure_database_connection() -> None:
    """
    Reopens the shared connection when the database has closed it.

    A database restart, a redeploy or an idle timeout closes the connection; without this every
    later request would fail with "connection already closed" until the app was restarted.

    Args:
        None

    Returns:
        None

    Raises:
        None

    Example:
        >>> # Runs automatically before every request.
    """
    global conn
    if getattr(conn, 'closed', 1) == 0:
        return
    try:
        conn = psycopg2.connect(database=s_databasename, user=s_username, password=s_password, host=s_host, port=n_port)
        logger.info("Reconnected to PostgreSQL")
    except (Exception, psycopg2.Error) as error:
        logger.error("Could not reconnect to PostgreSQL: %s", error)


@app.teardown_request
def end_database_transaction(error: Optional[BaseException]) -> None:
    """
    Ends the shared connection's open transaction once a request finishes.

    psycopg2 starts a transaction on the first query, so a read-only route that never commits would
    leave the connection "idle in transaction", holding table locks that block schema changes and
    migrations. Routes that changed data have already committed, so this rolls back nothing of theirs.

    Args:
        error: The unhandled exception from the request, if any.

    Returns:
        None

    Raises:
        None

    Example:
        >>> # Runs automatically after every request.
    """
    try:
        conn.rollback()
    except Exception as e:
        logger.warning("Could not end the database transaction after a request: %s", e)


@app.before_request
def require_login() -> Optional[Response]:
    """
    Require a session and CSRF token before accessing financial resources.

    Args:
        None

    Returns:
        A redirect or JSON error for unauthorized requests; None otherwise.

    Raises:
        None

    Example:
        >>> # Unauthenticated GET /accounts/bank returns 401.
    """
    if request.endpoint in ('login', 'static'):
        return None
    if not session.get('authenticated'):
        logger.warning("Unauthenticated request to %s", request.path)
        # Report pages are listed in otm.web.reports, so a new report needs no change here
        if request.endpoint in ('index', 'rules_page', 'new_rule_page', 'rule_suggestions_page',
                                'journal_entries_page', 'help_index_page', 'help_topic_page', 'bank_account_transactions_page',
                                'chart_of_accounts_page', 'gl_transactions_page', 'lookup_page',
                                'new_ledger_account_page', 'edit_ledger_account_page',
                                'bank_accounts_setup_page', 'new_bank_account_page', 'edit_bank_account_page',
                                'system_accounts_page', 'edit_rule_page', 'export_configuration_page',
                                'import_bank_files_page',
                                'transaction_search_page') \
                or request.endpoint in {report.endpoint for report in reports.REPORTS}:
            return redirect(url_for('login'))
        return make_response(jsonify({'error': 'Authentication required'}), 401)
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        token = request.headers.get('X-CSRF-Token', '')
        if not hmac.compare_digest(token, session.get('csrf_token', '')):
            logger.warning("Invalid CSRF token for %s", request.path)
            return make_response(jsonify({'error': 'Invalid CSRF token'}), 403)
    return None


@app.route('/login', methods=['GET', 'POST'])
def login() -> Response:
    """
    GET /login renders the sign-in page; POST /login authenticates a password.

    Args:
        None (POST body: JSON object with a password)

    Returns:
        200: HTML page or JSON message and CSRF token.
        400: Missing or invalid JSON body.
        401: Incorrect password.

    Raises:
        None

    Example:
        >>> # POST /login with {"password": "your configured password"}
    """
    if request.method == 'GET':
        return render_template('login.html')
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get('password'), str):
        logger.warning("Invalid login request")
        return make_response(jsonify({'error': 'Password required'}), 400)
    supplied = hashlib.sha256(data['password'].encode('utf-8')).digest()
    expected = hashlib.sha256(api_password.encode('utf-8')).digest()
    if not hmac.compare_digest(supplied, expected):
        logger.warning("Incorrect API password")
        return make_response(jsonify({'error': 'Invalid password'}), 401)
    session.clear()
    session.permanent = True
    session['authenticated'] = True
    session['csrf_token'] = secrets.token_urlsafe(32)
    return jsonify({'message': 'Logged in', 'csrf_token': session['csrf_token']})


@app.route('/logout', methods=['POST'])
def logout() -> Response:
    """
    POST /logout clears the current session.

    Args:
        None

    Returns:
        200: JSON confirmation.

    Raises:
        None

    Example:
        >>> # POST /logout with the session CSRF header.
    """
    session.clear()
    return jsonify({'message': 'Logged out'})

# ---------------------------------------------------------
# ROUTES
# ---------------------------------------------------------
@app.route('/')
def index() -> Response:
    """
    GET /

    Renders the summary page: net worth as at today (asset accounts less liability accounts), total assets
    against total debt, the largest asset accounts, and the data freshness date. The page loads its data from
    /accounts/books/balances and /accounts/bank/data-as-at.

    Args:
        None

    Returns:
        200: HTML summary page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/
    """
    return render_template('index.html')

@app.route('/summary/populate', methods=['PUT'])
def get_summary() -> Response:
    """
    PUT /summary/populate

    Triggers recalculation of the fact.account_summary_by_month table by calling
    the populate_account_summary_by_month stored procedure.

    Args:
        None

    Returns:
        200: Confirmation string on success.

    Raises:
        None

    Example:
        >>> # PUT http://localhost:5000/summary/populate
    """
    summary.populate_account_summary_by_month(conn)
    return 'Population of fact.account_summary_by_month complete'

@app.route('/rules/expense', methods=['POST'])
def add_expense_rule() -> Response:
    """
    POST /rules/expense

    Creates a new expense import rule by calling bank.save_import_rule: matching
    withdrawals are debited to the expense account and credited to the cash account.
    Accepts a JSON body containing the rule fields (see stored procedure parameters).
    Empty strings in optional fields are normalised to None before the DB call.

    Args:
        None (body: JSON object with rule fields, including s_expense_account and s_cash_account)

    Returns:
        200: { "message": "Rule added successfully" }
        400: { "error": str } — body is not a JSON object.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/rules/expense
        >>> # Body: { "s_expense_account": "Groceries", "s_cash_account": "ANZ Cheque", "s_details": "COUNTDOWN" }
    """
    return _add_import_rule('expense')

@app.route('/rules/income', methods=['POST'])
def add_income_rule() -> Response:
    """
    POST /rules/income

    Creates a new income import rule by calling bank.save_import_rule: matching
    deposits are debited to the cash account and credited to the income account.
    Takes the same body as POST /rules/expense, with s_income_account in place of s_expense_account,
    and b_is_deposit defaulting to true.

    Args:
        None (body: JSON object with rule fields, including s_income_account and s_cash_account)

    Returns:
        200: { "message": "Rule added successfully" }
        400: { "error": str } — body is not a JSON object.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/rules/income
        >>> # Body: { "s_income_account": "Salary", "s_cash_account": "ANZ Cheque", "s_particulars": "SALARY" }
    """
    return _add_import_rule('income')

@app.route('/rules/asset-purchase', methods=['POST'])
def add_asset_purchase_rule() -> Response:
    """
    POST /rules/asset-purchase

    Creates a new asset-purchase import rule by calling bank.save_import_rule:
    matching withdrawals are debited to the asset account (for example Shares) and credited to the cash account.
    Takes the same body as POST /rules/expense, with s_purchased_asset_account in place of s_expense_account.
    The rule only ever matches withdrawals, so any b_is_deposit in the body is ignored.

    Args:
        None (body: JSON object with rule fields, including s_purchased_asset_account and s_cash_account)

    Returns:
        200: { "message": "Rule added successfully" }
        400: { "error": str } — body is not a JSON object.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/rules/asset-purchase
        >>> # Body: { "s_purchased_asset_account": "Shares", "s_cash_account": "ANZ Cheque", "s_details": "SHARESIES" }
    """
    return _add_import_rule('asset-purchase')

@app.route('/rules/transfer-in', methods=['POST'])
def add_transfer_in_rule() -> Response:
    """
    POST /rules/transfer-in

    Creates a transfer-in import rule by calling bank.save_import_rule:
    matching deposits (money arriving from another of your own accounts, for example a mortgage payment
    received) are debited to the cash account and credited to Cash in Transit (the account chosen in
    Setup > System accounts, unless the body names another). The cash account may be an
    asset or a liability, such as a mortgage. Takes the same body as POST /rules/expense, with
    s_cash_in_transit_account (optional) in place of s_expense_account. The rule only
    ever matches deposits, so any b_is_deposit in the body is ignored.

    Args:
        None (body: JSON object with rule fields, including s_cash_account)

    Returns:
        200: { "message": "Rule added successfully" }
        400: { "error": str } — body is not a JSON object.
        500: { "error": str } — database or server error, such as an account that does not exist.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/rules/transfer-in
        >>> # Body: { "s_cash_account": "ANZ Mortgage", "s_details": "AP#26376233" }
    """
    return _add_import_rule('transfer-in')

@app.route('/rules/transfer-out', methods=['POST'])
def add_transfer_out_rule() -> Response:
    """
    POST /rules/transfer-out

    Creates a transfer-out import rule by calling bank.save_import_rule:
    matching withdrawals (money leaving for another of your own accounts) are debited to Cash in Transit and
    credited to the cash account. Takes the same body as POST /rules/transfer-in. The rule only ever matches
    withdrawals, so any b_is_deposit in the body is ignored.

    Args:
        None (body: JSON object with rule fields, including s_cash_account)

    Returns:
        200: { "message": "Rule added successfully" }
        400: { "error": str } — body is not a JSON object.
        500: { "error": str } — database or server error, such as an account that does not exist.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/rules/transfer-out
        >>> # Body: { "s_cash_account": "ANZ Cheque", "s_details": "MORTGAGE PAYMENT" }
    """
    return _add_import_rule('transfer-out')

def _add_import_rule(kind: str) -> Response:
    """
    Creates an expense, income, asset-purchase, transfer-in or transfer-out import rule from the JSON request body.

    Args:
        kind: 'expense', 'income', 'asset-purchase', 'transfer-in' or 'transfer-out'; picks the rule type
            and the account field in the body.

    Returns:
        200 with a message, 400 when the body is not a JSON object, or 500 for a database or server error.

    Raises:
        None

    Example:
        >>> _add_import_rule('income')
    """
    account_field = rules.ACCOUNT_FIELD[kind]
    default_is_deposit = DEFAULT_IS_DEPOSIT[kind]
    # Only expense and income rules take their direction from the body; the other kinds fix it
    is_direction_from_body = kind in ('expense', 'income')
    cur = None
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            logger.warning("Invalid body for adding an %s rule: %r", kind, data)
            return jsonify({'error': 'Body must be a JSON object'}), 400

        # Extract parameters from JSON payload
        params = {
            account_field: data.get(account_field),
            's_cash_account': data.get('s_cash_account'),
            'n_priority': data.get('n_priority', 0),
            's_bank_account': data.get('s_bank_account'),
            'b_is_deposit': data.get('b_is_deposit', default_is_deposit) if is_direction_from_body else default_is_deposit,
            's_type': data.get('s_type'),
            's_other_party_bank_account_number': data.get('s_other_party_bank_account_number'),
            's_details': data.get('s_details'),
            's_particulars': data.get('s_particulars'),
            's_code': data.get('s_code'),
            's_reference': data.get('s_reference'),
            's_ofx_name': data.get('s_ofx_name'),
            's_ofx_memo': data.get('s_ofx_memo'),
            's_wildcard_field': data.get('s_wildcard_field'),
            's_bank_account_type': data.get('s_bank_account_type')
        }
        
        # Convert empty strings to None for optional fields (excluding boolean/int fields)
        for k, v in params.items():
            if v == "" and k not in ['b_is_deposit', 'n_priority']:
                params[k] = None
        # A blank transfer account is left as NULL, so the stored function uses the Cash in Transit account
        # chosen in Setup > System accounts
        cur = conn.cursor()
        params['s_import_rule_type'] = KIND_TO_TYPE[kind]
        params['s_account'] = params.pop(account_field)
        sql = """
            SELECT bank.save_import_rule(
                s_import_rule_type := %(s_import_rule_type)s::varchar,
                s_account := %(s_account)s::varchar,
                s_cash_account := %(s_cash_account)s::varchar,
                n_priority := %(n_priority)s::int2,
                s_bank_account := %(s_bank_account)s::varchar,
                b_is_deposit := %(b_is_deposit)s::boolean,
                s_type := %(s_type)s::varchar,
                s_other_party_bank_account_number := %(s_other_party_bank_account_number)s::varchar,
                s_details := %(s_details)s::varchar,
                s_particulars := %(s_particulars)s::varchar,
                s_code := %(s_code)s::varchar,
                s_reference := %(s_reference)s::varchar,
                s_ofx_name := %(s_ofx_name)s::varchar,
                s_ofx_memo := %(s_ofx_memo)s::varchar,
                s_wildcard_field := %(s_wildcard_field)s::varchar,
                s_bank_account_type := %(s_bank_account_type)s::varchar
            )
        """
        cur.execute(sql, params)
        conn.commit()
        
        return jsonify({'message': 'Rule added successfully'})
    except Exception as e:
        conn.rollback()
        logger.error("Error adding %s rule: %s", kind, e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    finally:
        if cur:
            cur.close()

@app.route('/rules/apply', methods=['POST'])
def apply_import_rules() -> Response:
    """
    POST /rules/apply

    Runs the import rules again over transactions that are already imported, through
    books.apply_import_rules: each is matched to its highest-priority rule (a transaction no rule matches, even
    one a rule matched before, goes back to uncategorised) and its ledger entry reposted when that could have
    changed it: the matched rule changed, there is no entry yet, or the rule was edited after the entry was written.
    Running it again with nothing changed reposts nothing. Accounts linked by hand are always kept; reset one from
    the bank transactions page first if the rules should decide it.

    Args:
        None (body: optional JSON object { bank_account_id (int, optional) — only this bank account })

    Returns:
        200: { "message": str, "count": int } — count of transactions whose ledger entry was reposted.
        400: { "error": str } — invalid body.
        404: { "error": str } — bank account not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/rules/apply
        >>> # Body: { "bank_account_id": 3 }
    """
    body = request.get_json(silent=True)
    if body is None:
        body = {}
    bank_account_id = body.get('bank_account_id') if isinstance(body, dict) else None
    if not isinstance(body, dict) or (bank_account_id is not None
            and (isinstance(bank_account_id, bool) or not isinstance(bank_account_id, int) or bank_account_id < 1)):
        logger.warning("Invalid body for applying import rules: %r", body)
        return jsonify({'error': 'bank_account_id must be a positive integer'}), 400

    cur = None
    try:
        cur = conn.cursor()
        cur.execute("SELECT books.apply_import_rules(%s::int4)", (bank_account_id,))
        count = cur.fetchone()[0]
        conn.commit()
        logger.info("Import rules applied to %s transactions", count)
        return jsonify({'message': f'Import rules applied to {count} transactions', 'count': count})
    except psycopg2.errors.NoDataFound as e:
        conn.rollback()
        logger.warning("Not found applying import rules: %s", e)
        return jsonify({'error': e.diag.message_primary}), 404
    except psycopg2.DatabaseError as e:
        conn.rollback()
        logger.error("Database error applying import rules: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        conn.rollback()
        logger.error("Unexpected error applying import rules: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    finally:
        if cur:
            cur.close()


@app.route('/rules', methods=['GET'])
def rules_page() -> Response:
    """
    GET /rules

    Renders the import rules management page.

    Args:
        None

    Returns:
        200: HTML rules page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/rules
    """
    return render_template('rules.html')

@app.route('/rules/suggestions', methods=['GET'])
def rule_suggestions_page() -> Response:
    """
    GET /rules/suggestions

    Renders the page that lists suggested import rules, derived from transactions linked by hand, to accept or reject
    one at a time. The page loads them from /rules/suggestions/list.

    Args:
        None

    Returns:
        200: HTML suggested-rules page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/rules/suggestions
    """
    return render_template('rule_suggestions.html')

@app.route('/rules/suggestions/list', methods=['GET'])
def list_rule_suggestions() -> Response:
    """
    GET /rules/suggestions/list

    Suggests wildcard import rules through bank.suggest_import_rules: patterns that transactions linked to an account by
    hand (and that no rule explains) always share, with the account they went to and that would make no false match
    (no categorised transaction in the rule's scope contains the pattern and went to another account).

    Args:
        None (query: min_support (int, optional, default 3) — fewest manual transactions a pattern must explain;
              limit (int, optional, default 50, at most 200))

    Returns:
        200: JSON array of { pattern, kind, account_id, account, scope, bank_account, bank_account_type, support,
             new_matches, examples }, most supported first.
        400: { "error": str } — a parameter is invalid.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/rules/suggestions/list?min_support=5
    """
    return _admin_action('list rule suggestions', lambda: jsonify(rule_suggestions.list_suggestions(conn, request.args)))

@app.route('/rules/suggestions/accept', methods=['POST'])
def accept_rule_suggestion() -> Response:
    """
    POST /rules/suggestions/accept

    Makes the wildcard rule a suggestion describes (low priority, no cash account, limited to the suggested bank
    account or bank account type), unless an identical rule exists, and optionally runs the rules.

    Args:
        None (body: JSON object { pattern (str), kind (expense, income or asset-purchase), account (str),
              scope (account, type or all), bank_account (str, for scope account),
              bank_account_type (str, for scope type), run_rules (bool, optional) })

    Returns:
        200: { "message": str, "created": bool, "count": int or null }.
        400: { "error": str } — invalid body, or an account that cannot be found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/rules/suggestions/accept
        >>> # Body: { "pattern": "countdown", "kind": "expense", "account": "Groceries", "scope": "all" }
    """
    return _admin_action('accept a rule suggestion',
                         lambda: jsonify(rule_suggestions.accept_suggestion(conn, request.get_json(silent=True))))

@app.route('/rules/suggestions/reject', methods=['POST'])
def reject_rule_suggestion() -> Response:
    """
    POST /rules/suggestions/reject

    Remembers that a suggested pattern is not wanted for an account, so it is not suggested again.

    Args:
        None (body: JSON object { pattern (str), account (str) })

    Returns:
        200: { "message": str }.
        400: { "error": str } — invalid body.
        404: { "error": str } — the account was not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/rules/suggestions/reject
        >>> # Body: { "pattern": "mobile", "account": "Groceries" }
    """
    return _admin_action('reject a rule suggestion',
                         lambda: jsonify(rule_suggestions.reject_suggestion(conn, request.get_json(silent=True))))

@app.route('/rules/new', methods=['GET'])
def new_rule_page() -> Response:
    """
    GET /rules/new

    Renders the page for adding an import rule of any kind (expense, income, asset purchase, transfer in or transfer
    out). The kind is chosen on the page; the optional query parameter kind picks the one it starts on, and an unknown
    kind starts on expense. The page saves through the POST /rules/<kind> routes.

    Args:
        None (query: kind (str, optional) — expense, income, asset-purchase, transfer-in or transfer-out)

    Returns:
        200: HTML add-rule page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/rules/new?kind=income
    """
    kind = request.args.get('kind', 'expense')
    return render_template('new_rule.html', kind=kind if kind in KIND_TO_TYPE else 'expense')

@app.route('/journal-entries', methods=['GET'])
def journal_entries_page() -> Response:
    """
    GET /journal-entries

    Renders the journal entries page: a form to post a manual entry and the list of entries posted so far.
    The page loads its data from /journal-entries/list and /accounts/books/chart.

    Args:
        None

    Returns:
        200: HTML journal entries page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/journal-entries
    """
    return render_template('journal_entries.html')

@app.route('/journal-entries/list', methods=['GET'])
def list_journal_entries() -> Response:
    """
    GET /journal-entries/list

    Returns the manual journal entries (GL type 1), newest first, each with its lines, from
    books.get_journal_entries. Results are paged by entry with limit and offset.

    Args:
        None (query params: limit (int, optional) — 1 to 200, defaults to 50;
              offset (int, optional) — 0 or more, defaults to 0)

    Returns:
        200: JSON array of { gl_grouping_id, gl_date, memo, lines: [{ account_id, account_code,
             account_description, debit_amount, credit_amount }] }.
        400: { "error": str } — invalid limit or offset.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/journal-entries/list?limit=20
    """
    def read() -> Response:
        try:
            limit = int(request.args.get('limit', journal.DEFAULT_PAGE_SIZE))
            offset = int(request.args.get('offset', 0))
        except ValueError:
            raise ValueError('limit and offset must be integers') from None
        return jsonify(journal.list_journal_entries(conn, limit, offset))
    return _admin_action('list journal entries', read)

@app.route('/journal-entries', methods=['POST'])
def add_journal_entry() -> Response:
    """
    POST /journal-entries

    Posts a manual journal entry (GL type 1) through books.insert_journal_entry_basic. Run the monthly
    population afterwards to refresh the summary reports.

    Args:
        None (body: JSON object { gl_date (YYYY-MM-DD), memo (str, max 256),
              debits: [{ account_id (int), amount (number > 0) }] (1 or 2 lines),
              credits: the same; the debits and credits must add up to the same total })

    Returns:
        200: { "message": "Journal entry posted", "gl_grouping_id": int }
        400: { "error": str } — invalid body, unbalanced entry, or an account that cannot be used.
        404: { "error": str } — an account was not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/journal-entries
        >>> # Body: { "gl_date": "2024-06-30", "memo": "Revalue shares",
        >>> #         "debits": [{ "account_id": 21, "amount": 500 }],
        >>> #         "credits": [{ "account_id": 30, "amount": 500 }] }
    """
    def add() -> Response:
        grouping_id = journal.add_journal_entry(conn, request.get_json(silent=True))
        return jsonify({'message': 'Journal entry posted', 'gl_grouping_id': grouping_id})
    return _admin_action('post a journal entry', add)

@app.route('/journal-entries/<int:grouping_id>', methods=['DELETE'])
def delete_journal_entry(grouping_id: int) -> Response:
    """
    DELETE /journal-entries/{grouping_id}

    Deletes a manual journal entry through books.delete_journal_entry. Entries posted from bank
    transactions or by the system cannot be deleted here.

    Args:
        grouping_id (int): The gl_grouping_id of the journal entry.

    Returns:
        200: { "message": "Journal entry deleted" }
        404: { "error": str } — no manual journal entry with that id.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # DELETE http://localhost:5000/journal-entries/42
    """
    def delete() -> Response:
        journal.delete_journal_entry(conn, grouping_id)
        return jsonify({'message': 'Journal entry deleted'})
    return _admin_action(f'delete journal entry {grouping_id}', delete)

@app.route('/rules/list', methods=['GET'])
def list_rules() -> Response:
    """
    GET /rules/list

    Returns all import rules from bank.get_import_rules as a JSON array.

    Args:
        None

    Returns:
        200: JSON array of import rule objects.
        500: { "error": str } — database error.

    Raises:
        Exception: Re-raised after returning a 500 response.

    Example:
        >>> # GET http://localhost:5000/rules/list
    """
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM bank.get_import_rules()")
        rows = cur.fetchall()
        cur.close()
        return jsonify([{
            'import_rule_id': row[0],
            'rule_type': row[1],
            'priority': row[2],
            'start_date': row[3].isoformat() if row[3] else None,
            'end_date': row[4].isoformat() if row[4] else None,
            'bank_account': row[5],
            'bank_account_type': row[6],
            'is_deposit': row[7],
            'transaction_type': row[8],
            'other_party_bank_account_number': row[9],
            'details': row[10],
            'particulars': row[11],
            'code': row[12],
            'reference': row[13],
            'ofx_name': row[14],
            'ofx_memo': row[15],
            'wildcard_field': row[16],
            'debit_account_1': row[17],
            'credit_account_1': row[18],
            'debit_account_2': row[19],
            'credit_account_2': row[20]
        } for row in rows])
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/rules/<int:rule_id>', methods=['DELETE'])
def delete_rule(rule_id: int) -> Response:
    """
    DELETE /rules/{rule_id}

    Deletes an import rule by ID using bank.delete_import_rule. A rule that bank transactions still refer
    to is refused with 409 and the number of transactions, unless the body says what happens to them:
    the remaining rules decide them again, or each is linked by hand to an account (the same account
    rules as PUT /accounts/bank/transactions/{id}/account). Transactions already linked or split by
    hand keep their account. Nothing is deleted or changed if any transaction cannot be handled.

    Args:
        rule_id (int): The primary key of the import rule to delete.
        None (optional body: JSON object { existing_transactions: "rules" | "account",
              account_id (int, required for "account") })

    Returns:
        200: { "message": "Rule deleted successfully" }
        400: { "error": str } — invalid body, or an account that cannot be used for a transaction.
        404: { "error": str } — the account was not found.
        409: { "error": str } — the rule is in use and the body did not say what to do.
        500: { "error": str } — database error.

    Raises:
        Exception: Re-raised after rolling back the transaction.

    Example:
        >>> # DELETE http://localhost:5000/rules/42
        >>> # DELETE http://localhost:5000/rules/42 with body { "existing_transactions": "account", "account_id": 21 }
    """
    body = request.get_json(silent=True)
    if body is not None and not isinstance(body, dict):
        logger.warning("Invalid body for deleting rule %s: %r", rule_id, body)
        return jsonify({'error': 'Body must be a JSON object'}), 400
    choice = (body or {}).get('existing_transactions')
    account_id = (body or {}).get('account_id')
    if choice not in (None, 'rules', 'account'):
        logger.warning("Invalid existing_transactions for deleting rule %s: %r", rule_id, choice)
        return jsonify({'error': "existing_transactions must be 'rules' or 'account'"}), 400
    # bool is an int subclass, so reject it explicitly
    if choice == 'account' and (isinstance(account_id, bool) or not isinstance(account_id, int) or account_id < 1):
        logger.warning("Invalid account_id for deleting rule %s: %r", rule_id, account_id)
        return jsonify({'error': 'account_id must be a positive integer'}), 400

    cur = None
    try:
        cur = conn.cursor()
        cur.execute("SELECT bank.delete_import_rule(%s::int4, %s::varchar, %s::int4)",
                    (rule_id, choice, account_id if choice == 'account' else None))
        conn.commit()
        return jsonify({'message': 'Rule deleted successfully'})
    except psycopg2.errors.ObjectInUse as e:
        conn.rollback()
        logger.warning("Rule %s is in use: %s", rule_id, e.diag.message_primary)
        return jsonify({'error': e.diag.message_primary}), 409
    except psycopg2.errors.NoDataFound as e:
        conn.rollback()
        logger.warning("Not found deleting rule %s: %s", rule_id, e.diag.message_primary)
        return jsonify({'error': e.diag.message_primary}), 404
    except psycopg2.errors.InvalidParameterValue as e:
        conn.rollback()
        logger.warning("Cannot delete rule %s as asked: %s", rule_id, e.diag.message_primary)
        return jsonify({'error': e.diag.message_primary}), 400
    except Exception as e:
        conn.rollback()
        logger.error("Error deleting rule %s: %s", rule_id, e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    finally:
        if cur:
            cur.close()

@app.route('/rules/<int:rule_id>', methods=['PUT'])
def update_rule(rule_id: int) -> Response:
    """
    PUT /rules/{rule_id}

    Replaces an existing import rule's priority, matching criteria and accounts through bank.save_import_rule.
    The rule keeps its type (expense, income, asset-purchase, transfer-in or transfer-out). The body takes the
    same fields as POST /rules/{kind} for that type (s_expense_account, s_income_account, s_purchased_asset_account
    or s_cash_in_transit_account; s_cash_account; n_priority; b_is_deposit; the s_* matching fields), plus optional
    d_start_date and d_end_date (kept when not given). Transactions already imported are not reprocessed: run
    POST /rules/apply afterwards.

    Args:
        rule_id (int): The primary key of the rule.

    Returns:
        200: { "message": "Rule updated successfully" }
        400: { "error": str } — invalid body, an account that does not exist, or a rule that cannot be edited
            (a retired type, or one that posts to more than one debit and credit account).
        404: { "error": str } — no such rule.
        500: { "error": str } — database error.

    Raises:
        Exception: Re-raised after rolling back the transaction.

    Example:
        >>> # PUT http://localhost:5000/rules/42 with body
        >>> # { "s_expense_account": "Groceries", "s_cash_account": "Cash", "n_priority": 5, "s_details": "%COUNTDOWN%" }
    """
    def update() -> Response:
        rules.update_rule(conn, rule_id, request.get_json(silent=True))
        return jsonify({'message': 'Rule updated successfully'})

    return _admin_action(f'update rule {rule_id}', update)

@app.route('/rules/<int:rule_id>/edit', methods=['GET'])
def edit_rule_page(rule_id: int) -> Response:
    """
    GET /rules/{rule_id}/edit

    Renders the page for editing an import rule: the add-rule page of the rule's type, filled in with the rule.
    The page loads the rule from /rules/list and saves it with PUT /rules/{rule_id}.

    Args:
        rule_id (int): The primary key of the rule.

    Returns:
        200: HTML edit-rule page.
        404: The rule does not exist.
        400: The rule cannot be edited (a retired type, or more than one debit and credit account).

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/rules/42/edit
    """
    try:
        kind = rules.get_rule_kind(conn, rule_id)
    except lookups.LookupNotFoundError as e:
        return make_response(str(e), 404)
    except ValueError as e:
        return make_response(str(e), 400)
    return render_template('new_rule.html', kind=kind, rule_id=rule_id)

@app.route('/accounts/bank', methods=['GET'])
def get_bank_accounts() -> Response:
    """
    GET /accounts/bank

    Returns the list of bank account descriptions from bank.get_bank_account_descriptions.

    Args:
        None

    Returns:
        200: JSON array of bank account description strings.
        500: { "error": str } — database error.

    Raises:
        Exception: Re-raised after returning a 500 response.

    Example:
        >>> # GET http://localhost:5000/accounts/bank
    """
    try:
        cur = conn.cursor()
        cur.execute("select description from bank.get_bank_account_descriptions()")
        rows = cur.fetchall()
        cur.close()
        return jsonify([row[0] for row in rows])
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/accounts/books', methods=['GET'])
def get_books_accounts() -> Response:
    """
    GET /accounts/books

    Returns chart-of-accounts entries from books.get_accounts, grouped by account type
    and ordered by description within each type, optionally filtered by account type via
    the account_type query parameter.

    Args:
        None (query param: account_type (str, optional) — filters accounts by type)

    Returns:
        200: JSON array of { account_id, account_code, description, account_type } objects.
        500: { "error": str } — database error.

    Raises:
        Exception: Re-raised after returning a 500 response.

    Example:
        >>> # GET http://localhost:5000/accounts/books?account_type=asset
    """
    try:
        account_type = request.args.get('account_type')
        cur = conn.cursor()
        # Use explicit casting as per AI_CODING_RULES.md
        cur.execute("SELECT account_id, account_code, description, account_type FROM books.get_accounts(%s::varchar)",
                    (account_type,))
        rows = cur.fetchall()
        cur.close()
        
        # Return list of objects containing ID, Code, Description and Type
        return jsonify([{
            'account_id': row[0],
            'account_code': row[1].strip() if row[1] else None,
            'description': row[2],
            'account_type': row[3]
        } for row in rows])
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/chart-of-accounts', methods=['GET'])
def chart_of_accounts_page() -> Response:
    """
    GET /chart-of-accounts

    Renders the chart of accounts page. Each account links to its general ledger
    transactions. The page loads its data from /accounts/books/chart.

    Args:
        None

    Returns:
        200: HTML chart of accounts page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/chart-of-accounts
    """
    return render_template('chart_of_accounts.html')

@app.route('/reports/bank-accounts-summary', methods=['GET'])
def bank_accounts_summary_page() -> Response:
    """
    GET /reports/bank-accounts-summary

    Renders the bank accounts summary: every bank account with its type, dates, transaction count and
    current balance, each linking to its transactions. The page loads its data from /accounts/bank/balances.

    Args:
        None

    Returns:
        200: HTML bank accounts summary page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/reports/bank-accounts-summary
    """
    return render_template('bank_accounts_summary.html')

@app.route('/reports/balance-sheet', methods=['GET'])
def balance_sheet_page() -> Response:
    """
    GET /reports/balance-sheet

    Renders the balance sheet: asset, liability and equity accounts with their balances at the end of a
    chosen year and month, and the income less expenses to date that balances them. Each account links to
    its general ledger transactions. The page loads its data from /accounts/books/balances and
    /accounts/books/date-range.

    Args:
        None (query param: period (str, optional) — YYYY-MM to show; defaults to the latest month with entries)

    Returns:
        200: HTML balance sheet page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/reports/balance-sheet?period=2026-06
    """
    return render_template('balance_sheet.html')

@app.route('/reports/net-worth', methods=['GET'])
def net_worth_page() -> Response:
    """
    GET /reports/net-worth

    Renders the net worth report: asset accounts less liability accounts at the end of a chosen year and
    month, with the balance of every account. Each account links to its general ledger transactions. The
    page loads its data from /accounts/books/balances and /accounts/books/date-range.

    Args:
        None (query param: period (str, optional) — YYYY-MM to show; defaults to the latest month with entries)

    Returns:
        200: HTML net worth page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/reports/net-worth?period=2026-06
    """
    return render_template('net_worth.html')

@app.route('/reports/profit-and-loss', methods=['GET'])
def profit_and_loss_page() -> Response:
    """
    GET /reports/profit-and-loss

    Renders the profit and loss report: income and expense accounts with their movement over a month,
    January to a month, or a whole year, and the profit or loss. Each account links to its general ledger
    transactions. The page loads its data from /accounts/books/balances (with from and to) and
    /accounts/books/date-range.

    Args:
        None (query params: period (str, optional) — YYYY-MM to show, defaulting to the latest month with
            entries; span (str, optional) — month, ytd or year, defaulting to month)

    Returns:
        200: HTML profit and loss page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/reports/profit-and-loss?period=2026-06&span=ytd
    """
    return render_template('profit_and_loss.html')

@app.route('/reports/net-worth-trend', methods=['GET'])
def net_worth_trend_page() -> Response:
    """
    GET /reports/net-worth-trend

    Renders the net worth trend: an area chart and a table of the net worth at the end of each of the 12
    months up to a chosen month. The page loads its data from /accounts/books/net-worth-by-month and
    /accounts/books/date-range.

    Args:
        None (query param: period (str, optional) — YYYY-MM of the last month shown; defaults to the latest
            month with entries)

    Returns:
        200: HTML net worth trend page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/reports/net-worth-trend?period=2026-11
    """
    return render_template('net_worth_trend.html')

@app.route('/chart-of-accounts/<int:account_id>', methods=['GET'])
def gl_transactions_page(account_id: int) -> Response:
    """
    GET /chart-of-accounts/{account_id}

    Renders the general ledger transactions page for one account. The page loads
    its data from /accounts/books/{account_id}/transactions.

    Args:
        account_id (int): Primary key of the books account.
        None (query params: from (str, optional) — the slug of a report in otm.web.reports; the back link
            then returns to that report. period (str, optional) — YYYY-MM the report was showing, and
            span (str, optional) — month, ytd or year; both are kept on the back link)

    Returns:
        200: HTML general ledger transactions page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/chart-of-accounts/1?from=profit-and-loss&period=2026-06&span=ytd
    """
    back_report = reports.find(request.args.get('from'))
    return render_template('gl_transactions.html', account_id=account_id, back_report=back_report,
                           back_period=reports.valid_period(request.args.get('period')),
                           back_span=reports.valid_span(request.args.get('span')))

@app.route('/accounts/books/chart', methods=['GET'])
def get_chart_of_accounts() -> Response:
    """
    GET /accounts/books/chart

    Returns the chart of accounts with balances from books.get_chart_of_accounts.
    Closed accounts are excluded unless the include_closed query parameter is true.

    Args:
        None (query param: include_closed (bool, optional) — defaults to false)

    Returns:
        200: JSON array of { account_id, account_code, description, account_type, open_date,
             close_date, balance, transaction_count }.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/books/chart?include_closed=true
    """
    cur = None
    try:
        is_include_closed = request.args.get('include_closed', 'false').lower() == 'true'
        cur = conn.cursor()
        cur.execute(
            "SELECT account_id, account_code, description, account_type, open_date, close_date, "
            "balance, transaction_count "
            "FROM books.get_chart_of_accounts(%s::boolean)",
            (is_include_closed,)
        )
        rows = cur.fetchall()
        return jsonify([{
            'account_id': row[0],
            'account_code': row[1],
            'description': row[2],
            'account_type': row[3],
            'open_date': row[4].isoformat() if row[4] else None,
            'close_date': row[5].isoformat() if row[5] else None,
            # numeric arrives as Decimal; JSON needs a float
            'balance': float(row[6]),
            'transaction_count': row[7]
        } for row in rows])
    except psycopg2.DatabaseError as e:
        conn.rollback()
        logger.error("Database error in get_chart_of_accounts: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        logger.error("Unexpected error in get_chart_of_accounts: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    finally:
        if cur:
            cur.close()

@app.route('/accounts/books/balances', methods=['GET'])
def get_account_balances() -> Response:
    """
    GET /accounts/books/balances

    Returns each account's balance (debits minus credits) up to a date, or over a date range, from
    books.get_account_balances. Used by the reports: balances at a date for the balance sheet, and the
    movement between two dates for a profit and loss. Accounts with no balance are returned only when open on `to`.

    Args:
        None (query params: to (str, required) — last ledger date, YYYY-MM-DD; from (str, optional) —
            first ledger date, YYYY-MM-DD; leave it out for the balance at `to`)

    Returns:
        200: JSON array of { account_id, account_code, description, account_type, open_date, close_date, balance }.
        400: { "error": str } — `to` missing, a date malformed, or `from` after `to`.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/books/balances?to=2026-06-30
        >>> # GET http://localhost:5000/accounts/books/balances?from=2026-04-01&to=2026-06-30
    """
    try:
        d_from, d_to = reports.parse_balance_period(request.args)
    except ValueError as e:
        logger.warning("Invalid request to get account balances: %s", e)
        return jsonify({'error': str(e)}), 400
    try:
        return jsonify(reports.get_account_balances(conn, d_from, d_to))
    except psycopg2.DatabaseError as e:
        conn.rollback()
        logger.error("Database error in get_account_balances: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        logger.error("Unexpected error in get_account_balances: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500

@app.route('/accounts/books/net-worth-by-month', methods=['GET'])
def get_net_worth_by_month() -> Response:
    """
    GET /accounts/books/net-worth-by-month

    Returns the net worth (asset accounts less liability accounts) at the end of each of the last months
    up to a date, from books.get_net_worth_by_month. Used by the net worth trend report.

    Args:
        None (query params: to (str, required) — any date in the last month wanted, YYYY-MM-DD; months (int,
            optional) — how many months, 1 to 120, default 12; exclude_revaluations (true or false, optional,
            default false) — leave out revaluations, the journal entries with a line on Revaluation Surplus)

    Returns:
        200: JSON array of { month_end, assets, liabilities, net_worth }, oldest month first. Months before
             the first ledger entry are left out, so the array is empty for an empty ledger.
        400: { "error": str } — `to` missing or malformed, `months` not a whole number from 1 to 120, or
             `exclude_revaluations` not true or false.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/books/net-worth-by-month?to=2026-11-30&months=12
    """
    try:
        d_to, months = reports.parse_trend_request(request.args)
        exclude_revaluations = reports.parse_exclude_revaluations(request.args)
    except ValueError as e:
        logger.warning("Invalid request to get net worth by month: %s", e)
        return jsonify({'error': str(e)}), 400
    try:
        return jsonify(reports.get_net_worth_by_month(conn, d_to, months, exclude_revaluations))
    except psycopg2.DatabaseError as e:
        conn.rollback()
        logger.error("Database error in get_net_worth_by_month: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        logger.error("Unexpected error in get_net_worth_by_month: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500

@app.route('/accounts/books/date-range', methods=['GET'])
def get_ledger_date_range() -> Response:
    """
    GET /accounts/books/date-range

    Returns the first and last dates that have general ledger entries, from books.get_gl_date_range.
    The reports use it to offer every year and month that has history.

    Args:
        None

    Returns:
        200: { first_date, last_date } as YYYY-MM-DD, both null when the ledger is empty.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/books/date-range
    """
    try:
        return jsonify(reports.get_date_range(conn))
    except psycopg2.DatabaseError as e:
        conn.rollback()
        logger.error("Database error in get_ledger_date_range: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        logger.error("Unexpected error in get_ledger_date_range: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500

@app.route('/accounts/books/<int:account_id>/transactions', methods=['GET'])
def get_gl_transactions(account_id: int) -> Response:
    """
    GET /accounts/books/{account_id}/transactions

    Returns the general ledger entries of one account, newest first, with a running
    balance, from books.get_gl_transactions. Results are paged with limit and offset.

    Args:
        account_id (int): Primary key of the books account.
        None (query params: limit (int, optional) — 1 to 1000, defaults to 200;
              offset (int, optional) — 0 or more, defaults to 0)

    Returns:
        200: JSON array of { gl_id, gl_date, gl_grouping_id, gl_type_id, gl_type, memo, debit_amount,
             credit_amount, running_balance, bank_transaction_id, matched_import_rule_id,
             bank_account_id and bank_transaction_date (of the source bank transaction, null when none) }.
        400: { "error": str } — invalid limit or offset.
        404: { "error": str } — account not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/books/1/transactions?limit=50&offset=50
    """
    cur = None
    try:
        try:
            limit = int(request.args.get('limit', 200))
            offset = int(request.args.get('offset', 0))
        except ValueError:
            logger.warning("Non-numeric limit/offset for account %s", account_id)
            return jsonify({'error': 'limit and offset must be integers'}), 400
        if not 1 <= limit <= 1000 or offset < 0:
            logger.warning("Out-of-range limit/offset (%s, %s) for account %s", limit, offset, account_id)
            return jsonify({'error': 'limit must be 1 to 1000 and offset must be 0 or more'}), 400

        cur = conn.cursor()
        cur.execute(
            "SELECT gl_id, gl_date, gl_grouping_id, memo, debit_amount, credit_amount, "
            "running_balance, bank_transaction_id, matched_import_rule_id, gl_type_id, gl_type_description, "
            "bank_account_id, bank_transaction_date "
            "FROM books.get_gl_transactions(%s::int, %s::int, %s::int)",
            (account_id, limit, offset)
        )
        rows = cur.fetchall()
        return jsonify([{
            'gl_id': row[0],
            'gl_date': row[1].isoformat(),
            'gl_grouping_id': row[2],
            'gl_type_id': row[9],
            'gl_type': row[10],
            'memo': row[3],
            # numeric arrives as Decimal; JSON needs a float
            'debit_amount': float(row[4]),
            'credit_amount': float(row[5]),
            'running_balance': float(row[6]),
            'bank_transaction_id': row[7],
            'matched_import_rule_id': row[8],
            'bank_account_id': row[11],
            'bank_transaction_date': row[12].isoformat() if row[12] else None
        } for row in rows])
    except psycopg2.errors.NoDataFound:
        conn.rollback()
        logger.warning("Account not found: %s", account_id)
        return jsonify({'error': f'Account {account_id} not found'}), 404
    except psycopg2.DatabaseError as e:
        conn.rollback()
        logger.error("Database error in get_gl_transactions (account_id=%s): %s", account_id, e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        logger.error("Unexpected error in get_gl_transactions (account_id=%s): %s", account_id, e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    finally:
        if cur:
            cur.close()

@app.route('/bank-accounts/<int:bank_account_id>', methods=['GET'])
def bank_account_transactions_page(bank_account_id: int) -> Response:
    """
    GET /bank-accounts/{bank_account_id}

    Renders the transaction history page for one bank account. The page loads
    its data from /accounts/bank/{bank_account_id}/transactions.

    Args:
        bank_account_id (int): Primary key of the bank account.

    Returns:
        200: HTML transaction history page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/bank-accounts/1
    """
    return render_template('bank_account_transactions.html', bank_account_id=bank_account_id)

@app.route('/accounts/bank/<int:bank_account_id>/transactions', methods=['GET'])
def get_bank_account_transactions(bank_account_id: int) -> Response:
    """
    GET /accounts/bank/{bank_account_id}/transactions

    Returns the transaction history of one bank account, newest first in the bank's order (processed
    date, then the line's place in its import file), from bank.get_bank_transactions. Results are paged
    with limit and offset, or limited to one calendar month with month (which then allows up to 1000
    rows by default); a transaction belongs to the month it was processed in, or its transaction date's
    month when it has no processed date.
    balance is the figure the bank supplied (may be null); running_balance is computed
    from the account's opening balance and the amounts in the bank's order; balance_variance is
    balance minus running_balance (null when the bank gave no balance; for rows imported before
    file order was stored, only on the last transaction of each processed date).

    Args:
        bank_account_id (int): Primary key of the bank account.
        None (query params: limit (int, optional) — 1 to 1000, defaults to 200 (1000 with month);
              offset (int, optional) — 0 or more, defaults to 0;
              month (str, optional) — YYYY-MM, only transactions processed in that month)

    Returns:
        200: JSON array of { transaction_id, transaction_date, processed_date, amount, balance,
             running_balance, balance_variance,
             bank_account_number, other_party_bank_account_number, transaction_type, details,
             particulars, code, reference, ofx_name, ofx_memo, matched_import_rule_id,
             manual_account_id (account linked by hand, null when none),
             ledger_account (ledger account(s) on the non-bank side of the entry),
             splits (null, or the two { account_id, amount } lines the transaction was split into by hand),
             transfer_link (null, or { transaction_id, bank_account_id, bank_account, transaction_date,
             processed_date, amount, is_automatic } for the other side of a transfer between your own accounts) }.
        400: { "error": str } — invalid limit, offset or month.
        404: { "error": str } — bank account not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/bank/1/transactions?limit=50&offset=50
        >>> # GET http://localhost:5000/accounts/bank/1/transactions?month=2026-11
    """
    cur = None
    try:
        try:
            month = request.args.get('month')
            month_start = datetime.strptime(month, '%Y-%m').date() if month else None
        except ValueError:
            logger.warning("Invalid month %r for bank account %s", month, bank_account_id)
            return jsonify({'error': 'month must look like 2026-11'}), 400
        # A month is read in one go, so it may use the whole page size
        month_end = month_start.replace(day=calendar.monthrange(month_start.year, month_start.month)[1]) if month_start else None
        try:
            limit = int(request.args.get('limit', 1000 if month_start else 200))
            offset = int(request.args.get('offset', 0))
        except ValueError:
            logger.warning("Non-numeric limit/offset for bank account %s", bank_account_id)
            return jsonify({'error': 'limit and offset must be integers'}), 400
        if not 1 <= limit <= 1000 or offset < 0:
            logger.warning("Out-of-range limit/offset (%s, %s) for bank account %s", limit, offset, bank_account_id)
            return jsonify({'error': 'limit must be 1 to 1000 and offset must be 0 or more'}), 400

        cur = conn.cursor()
        cur.execute(
            "SELECT transaction_id, transaction_date, processed_date, amount, balance, "
            "running_balance, balance_variance, "
            "bank_account_number, other_party_bank_account_number, transaction_type, details, "
            "particulars, code, reference, ofx_name, ofx_memo, matched_import_rule_id, "
            "manual_account_id, ledger_account, splits, transfer_link "
            "FROM bank.get_bank_transactions(%s::int, %s::int, %s::int, %s::date, %s::date)",
            (bank_account_id, limit, offset, month_start, month_end)
        )
        rows = cur.fetchall()
        return jsonify([{
            'transaction_id': row[0],
            'transaction_date': row[1].isoformat(),
            'processed_date': row[2].isoformat() if row[2] else None,
            # numeric arrives as Decimal; JSON needs a float
            'amount': float(row[3]),
            'balance': float(row[4]) if row[4] is not None else None,
            'running_balance': float(row[5]),
            'balance_variance': float(row[6]) if row[6] is not None else None,
            'bank_account_number': row[7],
            'other_party_bank_account_number': row[8],
            'transaction_type': row[9],
            'details': row[10],
            'particulars': row[11],
            'code': row[12],
            'reference': row[13],
            'ofx_name': row[14],
            'ofx_memo': row[15],
            'matched_import_rule_id': row[16],
            'manual_account_id': row[17],
            'ledger_account': row[18],
            # jsonb arrives parsed; amounts are numbers already
            'splits': row[19],
            'transfer_link': row[20]
        } for row in rows])
    except psycopg2.errors.NoDataFound:
        conn.rollback()
        logger.warning("Bank account not found: %s", bank_account_id)
        return jsonify({'error': f'Bank account {bank_account_id} not found'}), 404
    except psycopg2.DatabaseError as e:
        conn.rollback()
        logger.error("Database error in get_bank_account_transactions (bank_account_id=%s): %s", bank_account_id, e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        logger.error("Unexpected error in get_bank_account_transactions (bank_account_id=%s): %s", bank_account_id, e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    finally:
        if cur:
            cur.close()


@app.route('/accounts/bank/<int:bank_account_id>/transaction-months', methods=['GET'])
def get_bank_account_transaction_months(bank_account_id: int) -> Response:
    """
    GET /accounts/bank/{bank_account_id}/transaction-months

    Returns the calendar months that have transactions for one bank account, newest first,
    from bank.get_bank_transaction_months. A transaction counts in the month it was processed in
    (its transaction date's month when it has no processed date).

    Args:
        bank_account_id (int): Primary key of the bank account.

    Returns:
        200: JSON array of { month (str, YYYY-MM), transaction_count (int) }.
        404: { "error": str } — bank account not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/bank/1/transaction-months
    """
    cur = None
    try:
        cur = conn.cursor()
        cur.execute("SELECT month_start, transaction_count FROM bank.get_bank_transaction_months(%s::int)",
                    (bank_account_id,))
        return jsonify([{'month': row[0].strftime('%Y-%m'), 'transaction_count': row[1]} for row in cur.fetchall()])
    except psycopg2.errors.NoDataFound:
        conn.rollback()
        logger.warning("Bank account not found: %s", bank_account_id)
        return jsonify({'error': f'Bank account {bank_account_id} not found'}), 404
    except psycopg2.DatabaseError as e:
        conn.rollback()
        logger.error("Database error in get_bank_account_transaction_months (bank_account_id=%s): %s", bank_account_id, e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        logger.error("Unexpected error in get_bank_account_transaction_months (bank_account_id=%s): %s", bank_account_id, e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    finally:
        if cur:
            cur.close()


def _set_bank_transaction_account(transaction_id: int, account_id: Optional[int]) -> Response:
    """
    Links a bank transaction to a ledger account, or unlinks it, through books.set_bank_transaction_account.

    Args:
        transaction_id: Primary key of the bank transaction.
        account_id: The revenue, expense, asset or liability account to link, or None to go back to the import rules.

    Returns:
        200 with a message, 400 for a transaction or account of the wrong kind, 404 when either is
        not found, or 500 for a database or server error.

    Raises:
        None

    Example:
        >>> _set_bank_transaction_account(12345, 42)
    """
    cur = None
    try:
        cur = conn.cursor()
        cur.execute("SELECT books.set_bank_transaction_account(%s::int8, %s::int4)", (transaction_id, account_id))
        conn.commit()
        return jsonify({'message': 'Transaction linked to account' if account_id is not None
                        else 'Transaction account link removed'})
    except psycopg2.errors.NoDataFound as e:
        conn.rollback()
        logger.warning("Not found linking bank transaction %s to account %s: %s", transaction_id, account_id, e)
        return jsonify({'error': e.diag.message_primary}), 404
    except psycopg2.errors.InvalidParameterValue as e:
        conn.rollback()
        logger.warning("Refused to link bank transaction %s to account %s: %s", transaction_id, account_id, e)
        return jsonify({'error': e.diag.message_primary}), 400
    except psycopg2.DatabaseError as e:
        conn.rollback()
        logger.error("Database error linking bank transaction %s to account %s: %s", transaction_id, account_id, e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        conn.rollback()
        logger.error("Unexpected error linking bank transaction %s to account %s: %s", transaction_id, account_id, e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    finally:
        if cur:
            cur.close()


@app.route('/accounts/bank/transactions/<int:transaction_id>/account', methods=['PUT'])
def set_bank_transaction_account(transaction_id: int) -> Response:
    """
    PUT /accounts/bank/transactions/{transaction_id}/account

    Links a bank transaction to an account instead of the one the import rules chose, and reposts its
    ledger entry. A deposit can go to a revenue account and a withdrawal to an expense account; a deposit can
    also go to an expense account, to reduce it (a friend paying back their share of a purchase). Either can
    go to an asset account (Cash in Transit for a transfer between your own bank accounts, or an asset such
    as Shares for a purchase or sale) or to a liability account (a withdrawal pays a loan down, a deposit
    draws it down). The bank account's own ledger account is refused. Import rules do not replace the link
    afterwards, and it replaces any split of the transaction.

    Args:
        transaction_id (int): Primary key of the bank transaction.
        None (body: JSON object { account_id (int) — the revenue, expense, asset or liability account to link })

    Returns:
        200: { "message": str }
        400: { "error": str } — invalid body, or the account is the wrong type for the transaction.
        404: { "error": str } — transaction or account not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # PUT http://localhost:5000/accounts/bank/transactions/12345/account
        >>> # Body: { "account_id": 42 }
    """
    body = request.get_json(silent=True)
    account_id = body.get('account_id') if isinstance(body, dict) else None
    # bool is an int subclass, so reject it explicitly
    if isinstance(account_id, bool) or not isinstance(account_id, int) or account_id < 1:
        logger.warning("Invalid account_id for bank transaction %s: %r", transaction_id, account_id)
        return jsonify({'error': 'account_id must be a positive integer'}), 400
    return _set_bank_transaction_account(transaction_id, account_id)


@app.route('/accounts/bank/transactions/<int:transaction_id>/split', methods=['PUT'])
def set_bank_transaction_split(transaction_id: int) -> Response:
    """
    PUT /accounts/bank/transactions/{transaction_id}/split

    Splits a bank transaction between two accounts, each with its own amount, and reposts its ledger entry.
    For example a 3,000.00 withdrawal can be 800.00 to the Mortgage liability and 2,200.00 to Mortgage Interest.
    Each account follows the rules of PUT .../account, the two amounts must be positive and add up to the
    transaction amount, and the accounts must differ. Import rules do not replace the split afterwards, and it
    replaces a single account link. DELETE .../account removes it.

    Args:
        transaction_id (int): Primary key of the bank transaction.
        None (body: JSON object { lines: [{ account_id (int), amount (number > 0) }, { ... }] } with exactly two lines)

    Returns:
        200: { "message": "Transaction split between two accounts" }
        400: { "error": str } — invalid body, an account of the wrong type, or amounts that do not add up.
        404: { "error": str } — transaction or account not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # PUT http://localhost:5000/accounts/bank/transactions/12345/split
        >>> # Body: { "lines": [{ "account_id": 21, "amount": 800 }, { "account_id": 54, "amount": 2200 }] }
    """
    def split() -> Response:
        bank_transactions.set_split(conn, transaction_id, request.get_json(silent=True))
        return jsonify({'message': 'Transaction split between two accounts'})
    return _admin_action(f'split bank transaction {transaction_id}', split)


@app.route('/accounts/bank/transactions/<int:transaction_id>/account', methods=['DELETE'])
def clear_bank_transaction_account(transaction_id: int) -> Response:
    """
    DELETE /accounts/bank/transactions/{transaction_id}/account

    Removes a manual account link or split and reposts the transaction's ledger entry from the import rules.

    Args:
        transaction_id (int): Primary key of the bank transaction.

    Returns:
        200: { "message": str }
        404: { "error": str } — transaction not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # DELETE http://localhost:5000/accounts/bank/transactions/12345/account
    """
    return _set_bank_transaction_account(transaction_id, None)


@app.route('/accounts/bank/transactions/<int:transaction_id>/transfer-link-candidates', methods=['GET'])
def get_transfer_link_candidates(transaction_id: int) -> Response:
    """
    GET /accounts/bank/transactions/{transaction_id}/transfer-link-candidates

    Lists the bank transactions that could be the other side of a transfer between your own accounts with this
    one, through bank.get_transfer_link_candidates: a different bank account, the same amount with the opposite
    sign, dated within 3 days (transaction dates have no time, so 3 days is the closest to 72 hours), not
    already linked, and with one of the two posted to Cash in Transit or both uncategorised. The closest date
    comes first. The list is empty when the transaction is already linked.

    Args:
        transaction_id (int): Primary key of the bank transaction.

    Returns:
        200: JSON array of { transaction_id, bank_account_id, bank_account, transaction_date, amount, details,
             particulars, code, reference, ofx_name, ofx_memo, day_difference }.
        404: { "error": str } — transaction not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/bank/transactions/12345/transfer-link-candidates
    """
    return _admin_action(
        f'list transfer link candidates for bank transaction {transaction_id}',
        lambda: jsonify(bank_transactions.transfer_link_candidates(conn, transaction_id)))


@app.route('/accounts/bank/transactions/<int:transaction_id>/transfer-link', methods=['PUT'])
def link_bank_transfer(transaction_id: int) -> Response:
    """
    PUT /accounts/bank/transactions/{transaction_id}/transfer-link

    Links this bank transaction to the other side of a transfer between your own bank accounts, through
    bank.link_transfer_transactions. The two transactions must be in different bank accounts, have the same amount
    with opposite signs, be dated within 3 days of each other, not already be linked to another transaction, and
    either have one of the two posted to Cash in Transit or both be uncategorised. A side that is uncategorised is
    linked to Cash in Transit as a manual choice, so import rules leave it alone; a side posted to any other
    account is left as it is. Linking a pair that is already linked does nothing.

    Args:
        transaction_id (int): Primary key of the bank transaction.
        None (body: JSON object { linked_transaction_id (int) — the other transaction })

    Returns:
        200: { "message": "Transactions linked" or "Transactions linked; n moved to Cash in Transit",
             "posted_count": int — transactions moved to Cash in Transit }
        400: { "error": str } — invalid body, or the pair breaks a rule (the message names it).
        404: { "error": str } — a transaction not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # PUT http://localhost:5000/accounts/bank/transactions/12345/transfer-link
        >>> # Body: { "linked_transaction_id": 12390 }
    """
    def link() -> Response:
        posted = bank_transactions.link_transfer(conn, transaction_id, request.get_json(silent=True))
        message = 'Transactions linked' + (f'; {posted} moved to Cash in Transit' if posted else '')
        return jsonify({'message': message, 'posted_count': posted})
    return _admin_action(f'link bank transaction {transaction_id} to another transaction', link)


@app.route('/accounts/bank/transactions/<int:transaction_id>/transfer-link', methods=['DELETE'])
def unlink_bank_transfer(transaction_id: int) -> Response:
    """
    DELETE /accounts/bank/transactions/{transaction_id}/transfer-link

    Removes the transfer link of a bank transaction (either transaction of the pair), through
    bank.unlink_transfer_transaction. Nothing happens when it has no link. The accounts the two transactions
    were posted to are left as they are.

    Args:
        transaction_id (int): Primary key of the bank transaction.

    Returns:
        200: { "message": "Transaction link removed" }
        404: { "error": str } — transaction not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # DELETE http://localhost:5000/accounts/bank/transactions/12345/transfer-link
    """
    def unlink() -> Response:
        bank_transactions.unlink_transfer(conn, transaction_id)
        return jsonify({'message': 'Transaction link removed'})
    return _admin_action(f'unlink bank transaction {transaction_id}', unlink)


@app.route('/accounts/bank/transactions/transfer-links/auto', methods=['POST'])
def auto_link_bank_transfers() -> Response:
    """
    POST /accounts/bank/transactions/transfer-links/auto

    Links every transfer between your own bank accounts that can be matched without guessing, through
    bank.auto_link_transfer_transactions: two unlinked transactions in different bank accounts with the same
    amount and opposite signs, within 3 days, that are the only match for each other, and either have one of the
    two posted to Cash in Transit or both uncategorised. The uncategorised side of each linked pair is posted to
    Cash in Transit (as a manual link, so import rules leave it alone). Same-day matches are made first.
    Transactions with more than one possible match are left to link by hand, and existing links never change.

    Args:
        None

    Returns:
        200: { "message": str, "count": int — pairs linked, "posted_count": int — transactions moved to Cash in Transit }
        400: { "error": str } — no Cash in Transit account is chosen yet.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/accounts/bank/transactions/transfer-links/auto
    """
    def auto_link() -> Response:
        count, posted = bank_transactions.auto_link_transfers(conn)
        message = f'Linked {count} transfer{"" if count == 1 else "s"}'
        if posted:
            message += f', {posted} transaction{"" if posted == 1 else "s"} moved to Cash in Transit'
        return jsonify({'message': message, 'count': count, 'posted_count': posted})
    return _admin_action('link transfers automatically', auto_link)

@app.route('/transaction-search', methods=['GET'])
def transaction_search_page() -> Response:
    """
    GET /transaction-search

    Renders the page that searches bank transactions by description and/or amount. The page loads its
    results from /accounts/bank/transactions/search.

    Returns:
        200: HTML search page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/transaction-search
    """
    return render_template('transaction_search.html')

@app.route('/accounts/bank/transactions/search', methods=['GET'])
def search_bank_transactions() -> Response:
    """
    GET /accounts/bank/transactions/search

    Finds bank transactions across every bank account, or in one, by words in their description and/or by
    amount, newest first (by processed date, or transaction date when not processed), through bank.search_bank_transactions. Every word in q must appear (ignoring case) in the
    details, particulars, code, reference, OFX name, OFX memo or other party account number. Amounts are compared by
    size, so a withdrawal of -45.20 matches an amount of 45.20; give the same value for amount_min and amount_max for
    an exact amount. At least one of q, amount_min and amount_max is required. Blank parameters count as absent.

    Args:
        None (query params: q (str, optional) — words to find;
              amount_min (number, optional) — 0 or more, at most two decimal places;
              amount_max (number, optional) — same, and not below amount_min;
              from (str, optional) — YYYY-MM-DD, earliest processed date (transaction date when not processed);
              to (str, optional) — YYYY-MM-DD, latest processed date (transaction date when not processed);
              bank_account_id (int, optional) — only search this bank account;
              limit (int, optional) — 1 to 500, defaults to 100;
              offset (int, optional) — 0 or more, defaults to 0)

    Returns:
        200: JSON array of { transaction_id, bank_account_id, bank_account, transaction_date, processed_date,
             amount, transaction_type, details, particulars, code, reference, ofx_name, ofx_memo,
             other_party_bank_account_number, ledger_account, total_count (matches before limit and offset) }.
        400: { "error": str } — invalid parameter, or nothing to search for.
        404: { "error": str } — bank_account_id not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/bank/transactions/search?q=countdown
        >>> # GET http://localhost:5000/accounts/bank/transactions/search?amount_min=45.20&amount_max=45.20&bank_account_id=1
    """
    return _admin_action(
        'search bank transactions',
        lambda: jsonify(bank_transactions.search_transactions(conn, request.args)))

@app.route('/accounts/bank/data-as-at', methods=['GET'])
def get_bank_data_as_at() -> Response:
    """
    GET /accounts/bank/data-as-at

    Returns the most recent bank transaction date, showing how up to date the
    imported data is, from bank.get_latest_transaction_date.

    Args:
        None

    Returns:
        200: { "latest_transaction_date": "YYYY-MM-DD" or null when no transactions exist }
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/bank/data-as-at
    """
    cur = None
    try:
        cur = conn.cursor()
        cur.execute("SELECT bank.get_latest_transaction_date()")
        latest = cur.fetchone()[0]
        return jsonify({'latest_transaction_date': latest.isoformat() if latest else None})
    except psycopg2.DatabaseError as e:
        conn.rollback()
        logger.error("Database error in get_bank_data_as_at: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        logger.error("Unexpected error in get_bank_data_as_at: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    finally:
        if cur:
            cur.close()

@app.route('/accounts/bank/balances', methods=['GET'])
def get_bank_account_balances() -> Response:
    """
    GET /accounts/bank/balances

    Returns each bank account with its current balance from
    bank.get_bank_accounts_with_balances. Closed accounts are excluded unless
    the include_closed query parameter is true.

    Args:
        None (query param: include_closed (bool, optional) — defaults to false)

    Returns:
        200: JSON array of { bank_account_id, description, bank_account_type, open_date,
             close_date, current_balance, last_transaction_date, transaction_count,
             ledger_account_id, ledger_account_code, ledger_account }. The ledger_account
             fields name the chart of accounts account the bank account is linked to, and are
             null when it has none.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/bank/balances?include_closed=true
    """
    cur = None
    try:
        is_include_closed = request.args.get('include_closed', 'false').lower() == 'true'
        cur = conn.cursor()
        cur.execute(
            "SELECT bank_account_id, description, bank_account_type, open_date, close_date, "
            "current_balance, last_transaction_date, transaction_count, "
            "ledger_account_id, ledger_account_code, ledger_account "
            "FROM bank.get_bank_accounts_with_balances(%s::boolean)",
            (is_include_closed,)
        )
        rows = cur.fetchall()
        return jsonify([{
            'bank_account_id': row[0],
            'description': row[1],
            'bank_account_type': row[2],
            'open_date': row[3].isoformat() if row[3] else None,
            'close_date': row[4].isoformat() if row[4] else None,
            # numeric arrives as Decimal; JSON needs a float
            'current_balance': float(row[5]),
            'last_transaction_date': row[6].isoformat() if row[6] else None,
            'transaction_count': row[7],
            'ledger_account_id': row[8],
            'ledger_account_code': row[9],
            'ledger_account': row[10]
        } for row in rows])
    except psycopg2.DatabaseError as e:
        conn.rollback()
        logger.error("Database error in get_bank_account_balances: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        logger.error("Unexpected error in get_bank_account_balances: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    finally:
        if cur:
            cur.close()


def _lookup_or_none(slug: str) -> Optional[lookups.LookupTable]:
    """
    Finds the lookup table for a URL slug.

    Args:
        slug: The slug from the URL.

    Returns:
        The lookup table, or None (after logging) for an unknown slug.

    Raises:
        None

    Example:
        >>> _lookup_or_none('gl-types').table
        'gl_type'
    """
    lookup = lookups.find(slug)
    if lookup is None:
        logger.warning("Unknown lookup table: %s", slug)
    return lookup


def _admin_action(description: str, action: Callable[[], Response]) -> Response:
    """
    Runs a lookup-table change and turns its failures into JSON error responses.

    Args:
        description: What is being done, for the log.
        action: Function that does the work and returns the success response.

    Returns:
        The action's response, or 400 (invalid body), 404 (row not found), 409 (conflict) or 500.

    Raises:
        None

    Example:
        >>> _admin_action('delete GL type 4', lambda: jsonify({'message': 'ok'}))
    """
    try:
        return action()
    except ValueError as e:
        logger.warning("Invalid request to %s: %s", description, e)
        return jsonify({'error': str(e)}), 400
    except lookups.LookupNotFoundError as e:
        logger.warning("Not found while trying to %s: %s", description, e)
        return jsonify({'error': str(e)}), 404
    except lookups.LookupConflictError as e:
        logger.warning("Refused to %s: %s", description, e)
        return jsonify({'error': str(e)}), 409
    except psycopg2.DatabaseError as e:
        logger.error("Database error trying to %s: %s", description, e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        logger.error("Unexpected error trying to %s: %s", description, e, exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.context_processor
def inject_lookup_tables() -> dict:
    """
    Makes the lookup tables, help topics and reports available to every template, for the Setup, Help and Banking and Accounting menus.

    Args:
        None

    Returns:
        { "lookup_tables": list of LookupTable, "help_topics": tuple of HelpTopic, "reports": tuple of Report,
          "environment_name": str or None }

    Raises:
        None

    Example:
        >>> # {% for lookup in lookup_tables %}, {% for topic in help_topics %} and {% for report in reports %} in base.html
    """
    return {'lookup_tables': list(lookups.LOOKUP_TABLES.values()), 'help_topics': help_topics.TOPICS,
            'reports': reports.REPORTS, 'environment_name': environment_name}


@app.route('/help', methods=['GET'])
def help_index_page() -> Response:
    """
    GET /help

    Renders the help index: one entry per help topic, with a one-line summary. Help is static
    content, so it has no JSON endpoint.

    Args:
        None

    Returns:
        200: HTML help index page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/help
    """
    return render_template('help/index.html')


@app.route('/help/<slug>', methods=['GET'])
def help_topic_page(slug: str) -> Response:
    """
    GET /help/{slug}

    Renders one help topic from templates/help/{slug}.html.

    Args:
        slug (str): The help topic's slug, as listed in otm.web.help_topics.

    Returns:
        200: HTML help topic page.
        404: Unknown slug.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/help/journal-entries
    """
    topic = help_topics.find(slug)
    if topic is None:
        logger.warning("Unknown help topic: %s", slug)
        return make_response('Unknown help topic', 404)
    return render_template(f'help/{topic.slug}.html', topic=topic)


@app.route('/lookups/<slug>', methods=['GET'])
def lookup_page(slug: str) -> Response:
    """
    GET /lookups/{slug}

    Renders the page for viewing and administering one lookup table (types) such as gl-types,
    ledger-account-types, bank-account-types, import-rule-types or banks.

    Args:
        slug (str): The lookup table's slug.

    Returns:
        200: HTML lookup table page.
        404: Unknown slug.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/lookups/gl-types
    """
    lookup = _lookup_or_none(slug)
    if lookup is None:
        return make_response('Unknown lookup table', 404)
    return render_template('lookup.html', lookup=lookup)


@app.route('/lookups/<slug>/list', methods=['GET'])
def list_lookup_rows(slug: str) -> Response:
    """
    GET /lookups/{slug}/list

    Returns every row of a lookup table with the number of rows that use it.

    Args:
        slug (str): The lookup table's slug.

    Returns:
        200: JSON array of { id, name, description, usage_count, is_protected }.
        404: { "error": str } — unknown slug.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/lookups/gl-types/list
    """
    lookup = _lookup_or_none(slug)
    if lookup is None:
        return jsonify({'error': f'Unknown lookup table {slug}'}), 404
    return _admin_action(f'list {slug}', lambda: jsonify(lookups.list_rows(conn, lookup)))


@app.route('/lookups/<slug>', methods=['POST'])
def add_lookup_row(slug: str) -> Response:
    """
    POST /lookups/{slug}

    Adds a row to a lookup table. The id is one more than the highest existing id.

    Args:
        slug (str): The lookup table's slug.
        None (body: JSON object { name (str, max 50), description (str) })

    Returns:
        200: { "message": "Row added successfully", "id": int }
        400: { "error": str } — invalid body.
        404: { "error": str } — unknown slug.
        409: { "error": str } — the name or description already exists.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/lookups/gl-types
        >>> # Body: { "name": "accrual", "description": "Accrual" }
    """
    lookup = _lookup_or_none(slug)
    if lookup is None:
        return jsonify({'error': f'Unknown lookup table {slug}'}), 404

    def add() -> Response:
        name, description = lookups.validate_body(request.get_json(silent=True), lookup)
        row_id = lookups.add_row(conn, lookup, name, description)
        return jsonify({'message': 'Row added successfully', 'id': row_id})
    return _admin_action(f'add a row to {slug}', add)


@app.route('/lookups/<slug>/<int:row_id>', methods=['PUT'])
def update_lookup_row(slug: str, row_id: int) -> Response:
    """
    PUT /lookups/{slug}/{row_id}

    Changes the name and description of a lookup row. Its id never changes, and the name of a
    built-in row cannot change.

    Args:
        slug (str): The lookup table's slug.
        row_id (int): The row's id.
        None (body: JSON object { name (str, max 50), description (str) })

    Returns:
        200: { "message": "Row updated successfully" }
        400: { "error": str } — invalid body.
        404: { "error": str } — unknown slug or row not found.
        409: { "error": str } — duplicate name or description, or a built-in row's name would change.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # PUT http://localhost:5000/lookups/gl-types/4
        >>> # Body: { "name": "accrual", "description": "Accrual entry" }
    """
    lookup = _lookup_or_none(slug)
    if lookup is None:
        return jsonify({'error': f'Unknown lookup table {slug}'}), 404

    def update() -> Response:
        name, description = lookups.validate_body(request.get_json(silent=True), lookup)
        lookups.update_row(conn, lookup, row_id, name, description)
        return jsonify({'message': 'Row updated successfully'})
    return _admin_action(f'update row {row_id} of {slug}', update)


@app.route('/lookups/<slug>/<int:row_id>', methods=['DELETE'])
def delete_lookup_row(slug: str, row_id: int) -> Response:
    """
    DELETE /lookups/{slug}/{row_id}

    Deletes a lookup row that nothing uses. Built-in rows cannot be deleted.

    Args:
        slug (str): The lookup table's slug.
        row_id (int): The row's id.

    Returns:
        200: { "message": "Row deleted successfully" }
        404: { "error": str } — unknown slug or row not found.
        409: { "error": str } — built-in row, or still used.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # DELETE http://localhost:5000/lookups/gl-types/4
    """
    lookup = _lookup_or_none(slug)
    if lookup is None:
        return jsonify({'error': f'Unknown lookup table {slug}'}), 404

    def delete() -> Response:
        lookups.delete_row(conn, lookup, row_id)
        return jsonify({'message': 'Row deleted successfully'})
    return _admin_action(f'delete row {row_id} of {slug}', delete)


@app.route('/bank-file-formats', methods=['GET'])
def bank_file_formats_page() -> Response:
    """
    GET /bank-file-formats

    Renders the page for viewing and administering which file formats each bank has, per kind of bank account.

    Args:
        None

    Returns:
        200: HTML page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/bank-file-formats
    """
    return render_template('bank_file_formats.html')


@app.route('/bank-file-formats/list', methods=['GET'])
def list_bank_file_formats() -> Response:
    """
    GET /bank-file-formats/list

    Returns every bank file format link and the banks, account types and formats links can be made from.

    Args:
        None

    Returns:
        200: { links: [{ bank_id, bank, bank_account_type_id, account_type, file_format, file_format_label,
            import_count }], banks: [{ id, name, description }], account_types: [{ id, name }],
            file_formats: [{ code, label }] }
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/bank-file-formats/list
    """
    return _admin_action('list bank file formats', lambda: jsonify(bank_formats.list_links(conn)))


@app.route('/bank-file-formats', methods=['POST'])
def add_bank_file_format() -> Response:
    """
    POST /bank-file-formats

    Links a file format to a bank for one kind of bank account.

    Args:
        None (body: JSON object { bank_id (int), bank_account_type_id (int), file_format (str) })

    Returns:
        200: { "message": "Bank file format added successfully" }
        400: { "error": str } — invalid body.
        404: { "error": str } — unknown bank or account type.
        409: { "error": str } — the link already exists.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/bank-file-formats
        >>> # Body: { "bank_id": 2, "bank_account_type_id": 1, "file_format": "ofx" }
    """
    def add() -> Response:
        bank_formats.add_link(conn, request.get_json(silent=True))
        return jsonify({'message': 'Bank file format added successfully'})
    return _admin_action('add a bank file format', add)


@app.route('/bank-file-formats/<int:bank_id>/<int:bank_account_type_id>/<file_format>', methods=['DELETE'])
def delete_bank_file_format(bank_id: int, bank_account_type_id: int, file_format: str) -> Response:
    """
    DELETE /bank-file-formats/{bank_id}/{bank_account_type_id}/{file_format}

    Removes a link. Files already imported stay.

    Args:
        bank_id (int): The bank.
        bank_account_type_id (int): The kind of bank account.
        file_format (str): The format code.

    Returns:
        200: { "message": "Bank file format deleted successfully" }
        404: { "error": str } — no such link.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # DELETE http://localhost:5000/bank-file-formats/2/1/ofx
    """
    def delete() -> Response:
        bank_formats.delete_link(conn, bank_id, bank_account_type_id, file_format)
        return jsonify({'message': 'Bank file format deleted successfully'})
    return _admin_action('delete a bank file format', delete)


@app.route('/chart-of-accounts/new', methods=['GET'])
def new_ledger_account_page() -> Response:
    """
    GET /chart-of-accounts/new

    Renders the page for adding a chart of accounts account.

    Args:
        None

    Returns:
        200: HTML account form page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/chart-of-accounts/new
    """
    return render_template('ledger_account_form.html', account_id=None)


@app.route('/chart-of-accounts/<int:account_id>/edit', methods=['GET'])
def edit_ledger_account_page(account_id: int) -> Response:
    """
    GET /chart-of-accounts/{account_id}/edit

    Renders the page for changing or deleting a chart of accounts account. The page loads the
    account from /accounts/books/{account_id}.

    Args:
        account_id (int): Primary key of the books account.

    Returns:
        200: HTML account form page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/chart-of-accounts/13/edit
    """
    return render_template('ledger_account_form.html', account_id=account_id)


@app.route('/accounts/books/<int:account_id>', methods=['GET'])
def get_ledger_account(account_id: int) -> Response:
    """
    GET /accounts/books/{account_id}

    Returns one chart of accounts account with its usage.

    Args:
        account_id (int): Primary key of the books account.

    Returns:
        200: { account_id, account_code, description, account_type, open_date, close_date,
             transaction_count, is_linked_to_bank_account, is_protected }.
        404: { "error": str } — account not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/books/13
    """
    return _admin_action(f'read account {account_id}',
                         lambda: jsonify(accounts.get_ledger_account(conn, account_id)))


@app.route('/accounts/books', methods=['POST'])
def add_ledger_account() -> Response:
    """
    POST /accounts/books

    Adds an account to the chart of accounts.

    Args:
        None (body: JSON object { account_code (str, max 10), description (str, max 50), account_type (str),
              open_date (YYYY-MM-DD), close_date (YYYY-MM-DD, optional) })

    Returns:
        200: { "message": "Account added successfully", "id": int }
        400: { "error": str } — invalid body.
        409: { "error": str } — the code or description already exists.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/accounts/books
        >>> # Body: { "account_code": "10201", "description": "Savings", "account_type": "asset",
        >>> #         "open_date": "2024-01-01" }
    """
    def add() -> Response:
        account_id = accounts.add_ledger_account(conn, request.get_json(silent=True))
        return jsonify({'message': 'Account added successfully', 'id': account_id})
    return _admin_action('add an account', add)


@app.route('/accounts/books/<int:account_id>', methods=['PUT'])
def update_ledger_account(account_id: int) -> Response:
    """
    PUT /accounts/books/{account_id}

    Changes a chart of accounts account. Built-in accounts keep their code, description and type, and
    the type of an account with entries or a bank account link cannot change.

    Args:
        account_id (int): Primary key of the books account.
        None (body: same JSON object as POST /accounts/books)

    Returns:
        200: { "message": "Account updated successfully" }
        400: { "error": str } — invalid body.
        404: { "error": str } — account not found.
        409: { "error": str } — duplicate, built-in or in-use rule broken.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # PUT http://localhost:5000/accounts/books/13
    """
    def update() -> Response:
        accounts.update_ledger_account(conn, account_id, request.get_json(silent=True))
        return jsonify({'message': 'Account updated successfully'})
    return _admin_action(f'update account {account_id}', update)


@app.route('/accounts/books/<int:account_id>', methods=['DELETE'])
def delete_ledger_account(account_id: int) -> Response:
    """
    DELETE /accounts/books/{account_id}

    Deletes an account that nothing uses. Built-in accounts and accounts with entries, a bank account
    link, import rules or a debt setup cannot be deleted.

    Args:
        account_id (int): Primary key of the books account.

    Returns:
        200: { "message": "Account deleted successfully" }
        404: { "error": str } — account not found.
        409: { "error": str } — built-in or in use.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # DELETE http://localhost:5000/accounts/books/13
    """
    def delete() -> Response:
        accounts.delete_ledger_account(conn, account_id)
        return jsonify({'message': 'Account deleted successfully'})
    return _admin_action(f'delete account {account_id}', delete)


@app.route('/import-bank-files', methods=['GET'])
def import_bank_files_page() -> Response:
    """
    GET /import-bank-files

    Renders the Tools page for importing bank files: pick a bank account and any number of OFX, QFX or ANZ Excel
    files. The page lists the accounts from /accounts/bank/balances and uploads the files to
    /accounts/bank/{bank_account_id}/import.

    Args:
        None

    Returns:
        200: HTML import bank files page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/import-bank-files
    """
    return render_template('import_bank_files.html')


@app.route('/accounts/bank/<int:bank_account_id>/import', methods=['POST'])
def import_bank_files(bank_account_id: int) -> Response:
    """
    POST /accounts/bank/{bank_account_id}/import

    Imports the uploaded bank files into a bank account. The format of each file (OFX/QFX, ANZ Excel account or
    mortgage) is worked out from the file and must be one the account's bank supports for that kind of account
    (see GET /bank-file-formats/list); otherwise the file fails. JSON files are not supported yet. Files are imported in name order, each in its own transaction, by the same
    code as python -m otm import, then the import rules, ledger entries and monthly summary are updated as for any
    import. Nothing is kept on disk; the file is recorded permanently in the database (bank.import_file, see
    GET /accounts/bank/{id}/imports). The import stops at the first file that fails (for example because it
    duplicates transactions already imported and overwrite is not set); files after it are skipped and files before
    it stay imported.

    With preview=true the files go through the real import in one transaction that is rolled back, so nothing is
    changed: the results show what would happen (a duplicate refusal, the transaction count and dates, the oldest and
    newest lines, the account id the OFX file carries beside the bank account's own, and earlier imports of the
    same file) before the person confirms by sending the same request without preview.

    Args:
        bank_account_id (int): Primary key of the bank account.
        None (multipart form: files (one or more bank files), overwrite (optional "true": replace transactions a
              file duplicates, with their ledger entries, links and splits), preview (optional "true": change
              nothing))

    Returns:
        200: { "message": str, "imported": int, "previewed": int, "failed": int, "skipped": int, "preview": bool,
             "results": [ { file_name, status ("imported", "previewed", "failed" or "skipped"), message, and for
             imported or previewed files file_format, transaction_count, first_date, last_date, file_account_id,
             account_external_id, first_lines and last_lines ([{date, amount, description}]), same_file_imports
             ([{import_file_id, bank_account, file_name, imported_at}]) and, when imported, import_file_id } ] }.
             A file that fails is reported in results, not as an HTTP error.
        400: { "error": str } — no files were sent.
        404: { "error": str } — bank account not found.
        413: { "error": str } — the upload is too large.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/accounts/bank/3/import
        >>> # Form: files=@2026-01.ofx, files=@2026-02.ofx, overwrite=true
    """
    uploads = [upload for upload in request.files.getlist('files') if upload.filename]
    if not uploads:
        logger.warning("Import for bank account %s sent no files", bank_account_id)
        return jsonify({'error': 'Choose at least one file to import'}), 400
    overwrite = request.form.get('overwrite', '').lower() in ('true', '1', 'on')
    is_preview = request.form.get('preview', '').lower() in ('true', '1', 'on')
    files = [(os.path.basename(upload.filename.replace('\\', '/')), upload.read()) for upload in uploads]
    try:
        results = bank_import.import_files(
            lambda: psycopg2.connect(database=s_databasename, user=s_username, password=s_password,
                                     host=s_host, port=n_port),
            bank_account_id, files, overwrite, is_preview)
    except BankAccountNotFoundError as e:
        logger.warning("Not found importing bank files: %s", e)
        return jsonify({'error': str(e)}), 404
    except psycopg2.DatabaseError as e:
        logger.error("Database error importing bank files: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        logger.error("Unexpected error importing bank files: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    counts = {status: sum(1 for result in results if result['status'] == status)
              for status in (bank_import.IMPORTED, bank_import.PREVIEWED, bank_import.FAILED, bank_import.SKIPPED)}
    done = counts['previewed'] if is_preview else counts['imported']
    return jsonify({'message': f"{'Would import' if is_preview else 'Imported'} {done} of {len(results)} file(s)",
                    'imported': counts['imported'], 'previewed': counts['previewed'], 'failed': counts['failed'],
                    'skipped': counts['skipped'], 'preview': is_preview, 'results': results})


@app.route('/accounts/bank/imports/<int:import_file_id>/void', methods=['POST'])
def void_bank_import(import_file_id: int) -> Response:
    """
    POST /accounts/bank/imports/{import_file_id}/void

    Undoes an import made by mistake, through bank.void_bank_import: the bank transactions it added and their ledger
    entries are deleted, together with any manual links, splits and transfer links on them, and the import's record
    is marked voided with the reason. The record and the file stay. With preview=true nothing is changed and the
    counts of what would be deleted are returned, so the person can confirm.

    Args:
        import_file_id (int): Primary key from /accounts/bank/{id}/imports.
        None (body: JSON object { reason (str, required), preview (bool, optional) })

    Returns:
        200: { "message": str, "preview": bool, "transactions": int, "gl_rows": int, "splits": int,
             "manual_links": int, "transfer_links": int } — what was (or, for a preview, would be) deleted.
        400: { "error": str } — no reason, an invalid body, or the import is already voided.
        404: { "error": str } — no such import.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/accounts/bank/imports/12/void
        >>> # Body: { "reason": "Imported into the wrong account" }
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get('reason', ''), str):
        logger.warning("Invalid body for voiding import %s: %r", import_file_id, body)
        return jsonify({'error': 'Body must be a JSON object with a text reason'}), 400
    is_preview = body.get('preview') is True
    try:
        effect = bank_file.void_import(conn, import_file_id, body.get('reason', ''), dry_run=is_preview)
    except ImportRecordNotFoundError as e:
        logger.warning("Not found voiding import: %s", e)
        return jsonify({'error': str(e)}), 404
    except ValueError as e:
        logger.warning("Refused to void import %s: %s", import_file_id, e)
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        conn.rollback()
        logger.error("Error voiding import %s: %s", import_file_id, e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    verb = 'Would delete' if is_preview else 'Voided the import and deleted'
    return jsonify({'message': f"{verb} {effect['transactions']} transaction(s) and {effect['gl_rows']} ledger row(s)",
                    'preview': is_preview, 'transactions': effect['transactions'], 'gl_rows': effect['gl_rows'],
                    'splits': effect['splits'], 'manual_links': effect['manual_links'],
                    'transfer_links': effect['transfer_links']})


@app.route('/accounts/bank/<int:bank_account_id>/imports', methods=['GET'])
def get_bank_account_imports(bank_account_id: int) -> Response:
    """
    GET /accounts/bank/{bank_account_id}/imports?limit=

    Lists the files imported into a bank account, newest first, from the permanent record in bank.import_file.
    Every successful import is recorded, including one that replaced duplicates.

    Args:
        bank_account_id (int): Primary key of the bank account.
        None (query: limit, 1 to 500, default 50)

    Returns:
        200: JSON array of { import_file_id, bank_account_id, bank_account, file_name, file_format, file_size,
             file_sha256, transaction_count, first_date, last_date, was_overwrite, imported_at, voided_at,
             void_reason } (the last two are null unless the import was voided).
        400: { "error": str } — invalid limit.
        404: { "error": str } — bank account not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/bank/3/imports?limit=10
    """
    try:
        limit = int(request.args.get('limit', '50'))
        if not 1 <= limit <= 500:
            raise ValueError
    except ValueError:
        logger.warning("Invalid limit for imports of bank account %s: %r", bank_account_id, request.args.get('limit'))
        return jsonify({'error': "'limit' must be a whole number from 1 to 500"}), 400
    try:
        return jsonify(bank_file.list_imports(conn, bank_account_id, limit))
    except BankAccountNotFoundError as e:
        logger.warning("Not found listing imports: %s", e)
        return jsonify({'error': str(e)}), 404
    except Exception as e:
        conn.rollback()
        logger.error("Error listing imports of bank account %s: %s", bank_account_id, e, exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/accounts/bank/imports/<int:import_file_id>/file', methods=['GET'])
def download_imported_file(import_file_id: int) -> Response:
    """
    GET /accounts/bank/imports/{import_file_id}/file

    Downloads the file exactly as it was imported, from the permanent record in bank.import_file.

    Args:
        import_file_id (int): Primary key from /accounts/bank/{id}/imports.

    Returns:
        200: the file, as an attachment under its original name.
        404: { "error": str } — no such import.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/bank/imports/12/file
    """
    try:
        file_name, data = bank_file.get_import_file(conn, import_file_id)
    except ImportRecordNotFoundError as e:
        logger.warning("Not found downloading imported file: %s", e)
        return jsonify({'error': str(e)}), 404
    except Exception as e:
        conn.rollback()
        logger.error("Error downloading imported file %s: %s", import_file_id, e, exc_info=True)
        return jsonify({'error': str(e)}), 500
    return send_file(io.BytesIO(data), mimetype='application/octet-stream', as_attachment=True, download_name=file_name)


@app.errorhandler(413)
def upload_too_large(error: Exception) -> Response:
    """
    Turns a request that exceeds MAX_CONTENT_LENGTH into a JSON error.

    Args:
        error: The exception Flask raised.

    Returns:
        413: { "error": str }

    Raises:
        None

    Example:
        >>> # POST /accounts/bank/3/import with more than 50 MB of files returns 413.
    """
    logger.warning("Upload refused as too large: %s", request.path)
    return jsonify({'error': f'The upload is larger than {MAX_UPLOAD_MB} MB. Import fewer files at a time.'}), 413


@app.route('/bank-accounts/new', methods=['GET'])
def new_bank_account_page() -> Response:
    """
    GET /bank-accounts/new

    Renders the page for adding a bank account with its ledger account and opening balance.

    Args:
        None

    Returns:
        200: HTML bank account form page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/bank-accounts/new
    """
    return render_template('bank_account_form.html', bank_account_id=None,
                           bank_account_types=bank_config.BANK_ACCOUNT_TYPES,
                           ledger_account_types=bank_config.LEDGER_ACCOUNT_TYPES)

@app.route('/bank-accounts', methods=['GET'])
def bank_accounts_setup_page() -> Response:
    """
    GET /bank-accounts

    Renders the Setup page for adding and editing bank accounts. The page loads
    its account list from /accounts/bank/balances.

    Args:
        None

    Returns:
        200: HTML bank account setup page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/bank-accounts
    """
    return render_template('bank_accounts_setup.html')


@app.route('/export-configuration', methods=['GET'])
def export_configuration_page() -> Response:
    """
    GET /export-configuration

    Renders the Setup page for downloading the configuration as a zip file, to set up another environment.
    The page downloads it from /config/export.

    Args:
        None

    Returns:
        200: HTML export configuration page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/export-configuration
    """
    return render_template('export_configuration.html')


@app.route('/config/export', methods=['GET'])
def export_configuration_zip() -> Response:
    """
    GET /config/export

    Downloads the configuration in the database as a zip file of the accounts-setup JSON files (account types, chart
    of accounts, system accounts, bank accounts with their opening balances, the dates calendar and import rules)
    under accounts-setup/, ready to unzip into another environment's private folder. Bank transactions and ledger
    entries are not included. bank-accounts.json holds each account with its opening balance. The zip holds private
    information.

    Args:
        None

    Returns:
        200: the zip file, as an attachment.
        400: { "error": str } — the data in the database would not pass the accounts-setup validation.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/config/export
    """
    def export() -> Response:
        cursor = conn.cursor()
        try:
            documents, skipped = export_configuration(cursor)
        finally:
            cursor.close()
            conn.rollback()  # a read: end the transaction
        for message in skipped:
            logger.warning("Not exported: %s", message)
        return send_file(io.BytesIO(build_zip(documents)), mimetype='application/zip', as_attachment=True,
                         download_name=f'on-the-money-config-{datetime.now():%Y%m%d}.zip')

    return _admin_action('export the configuration', export)


@app.route('/system-accounts', methods=['GET'])
def system_accounts_page() -> Response:
    """
    GET /system-accounts

    Renders the Setup page for choosing the ledger accounts the app itself relies on, such as the Cash in
    Transit account. The page loads and saves them through /accounts/books/system-accounts.

    Args:
        None

    Returns:
        200: HTML system accounts page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/system-accounts
    """
    return render_template('system_accounts.html')


@app.route('/accounts/books/system-accounts', methods=['GET'])
def get_system_accounts() -> Response:
    """
    GET /accounts/books/system-accounts

    Lists every system role with the ledger account chosen for it, through books.get_system_accounts. A role with
    no account chosen is listed with null account fields.

    Args:
        None

    Returns:
        200: JSON array of { role, title, description, account_type (the type of account it needs), account_id,
             account_code, account_description }. Today the only role is "cash_in_transit".
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/books/system-accounts
    """
    return _admin_action('list system accounts', lambda: jsonify(system_accounts.list_system_accounts(conn)))


@app.route('/accounts/books/system-accounts/<role>', methods=['PUT'])
def set_system_account(role: str) -> Response:
    """
    PUT /accounts/books/system-accounts/{role}

    Chooses the ledger account for a system role, through books.set_system_account. For cash_in_transit the
    account must be an asset account that is not a bank account's own ledger account. Existing import rules and
    ledger entries keep the account ids they have; only what is done from now on uses the new account.

    Args:
        role (str): The role, currently "cash_in_transit".
        None (body: JSON object { account_id (int) })

    Returns:
        200: { "message": "System account saved" }
        400: { "error": str } — invalid body, an account of the wrong type, or a bank account's ledger account.
        404: { "error": str } — unknown role, or the account does not exist.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # PUT http://localhost:5000/accounts/books/system-accounts/cash_in_transit
        >>> # Body: { "account_id": 42 }
    """
    def save() -> Response:
        system_accounts.set_system_account(conn, role, request.get_json(silent=True))
        return jsonify({'message': 'System account saved'})
    return _admin_action(f'set system account {role}', save)


@app.route('/bank-accounts/<int:bank_account_id>/edit', methods=['GET'])
def edit_bank_account_page(bank_account_id: int) -> Response:
    """
    GET /bank-accounts/{bank_account_id}/edit

    Renders the page for changing a bank account. The page loads the account from
    /accounts/bank/{bank_account_id}.

    Args:
        bank_account_id (int): Primary key of the bank account.

    Returns:
        200: HTML bank account form page.

    Raises:
        None

    Example:
        >>> # Browser navigation to http://localhost:5000/bank-accounts/1/edit
    """
    return render_template('bank_account_form.html', bank_account_id=bank_account_id,
                           bank_account_types=bank_config.BANK_ACCOUNT_TYPES,
                           ledger_account_types=bank_config.LEDGER_ACCOUNT_TYPES)


@app.route('/accounts/bank/<int:bank_account_id>', methods=['GET'])
def get_bank_account(bank_account_id: int) -> Response:
    """
    GET /accounts/bank/{bank_account_id}

    Returns one bank account with its default ledger account.

    Args:
        bank_account_id (int): Primary key of the bank account.

    Returns:
        200: { bank_account_id, description, account_type, bank, open_date, close_date, external_friendly_name,
             external_unique_identifier, ledger_account_id, ledger_account_code, ledger_account,
             transaction_count }.
        404: { "error": str } — bank account not found.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # GET http://localhost:5000/accounts/bank/1
    """
    return _admin_action(f'read bank account {bank_account_id}',
                         lambda: jsonify(accounts.get_bank_account(conn, bank_account_id)))


@app.route('/accounts/bank', methods=['POST'])
def add_bank_account() -> Response:
    """
    POST /accounts/bank

    Adds a bank account with its ledger account, default link and optional opening balance (posted
    against Opening Balance Equity, dated on the open date).

    Args:
        None (body: JSON object { description (str, max 50), account_type (cash, debt or credit),
              bank (str, name of a bank from GET /lookups/banks/list),
              open_date (YYYY-MM-DD), close_date (optional), external_friendly_name (optional),
              external_unique_identifier (optional), ledger_account_code (str, max 10),
              ledger_account_description (optional), ledger_account_type (asset or liability, optional),
              opening_balance (number, optional) })

    Returns:
        200: { "message": "Bank account added successfully", "id": int }
        400: { "error": str } — invalid body.
        409: { "error": str } — the description, ledger code/description or an external value exists.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # POST http://localhost:5000/accounts/bank
        >>> # Body: { "description": "Tractor Bank Savings", "account_type": "cash", "bank": "anz",
        >>> #         "open_date": "2024-01-01",
        >>> #         "ledger_account_code": "10102", "opening_balance": 500 }
    """
    def add() -> Response:
        bank_account_id = accounts.add_bank_account(conn, request.get_json(silent=True))
        return jsonify({'message': 'Bank account added successfully', 'id': bank_account_id})
    return _admin_action('add a bank account', add)


@app.route('/accounts/bank/<int:bank_account_id>', methods=['PUT'])
def update_bank_account(bank_account_id: int) -> Response:
    """
    PUT /accounts/bank/{bank_account_id}

    Changes a bank account's description, bank, dates and external identifiers. The type cannot change;
    close an account by setting its close date.

    Args:
        bank_account_id (int): Primary key of the bank account.
        None (body: JSON object { description, bank (optional, kept if omitted), open_date, close_date (optional),
              external_friendly_name (optional), external_unique_identifier (optional) })

    Returns:
        200: { "message": "Bank account updated successfully" }
        400: { "error": str } — invalid body.
        404: { "error": str } — bank account not found.
        409: { "error": str } — the description or an external value is used by another account.
        500: { "error": str } — database or server error.

    Raises:
        None

    Example:
        >>> # PUT http://localhost:5000/accounts/bank/1
    """
    def update() -> Response:
        accounts.update_bank_account(conn, bank_account_id, request.get_json(silent=True))
        return jsonify({'message': 'Bank account updated successfully'})
    return _admin_action(f'update bank account {bank_account_id}', update)


def main() -> None:
    """
    Starts the development server on loopback with the debugger disabled.

    Args:
        None

    Returns:
        None

    Raises:
        None

    Example:
        >>> main()  # equivalent to: python -m otm serve
    """
    app.run(host='127.0.0.1', debug=False)