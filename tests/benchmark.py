"""
Performance benchmarks for On The Money.

Builds a throwaway PostgreSQL database, fills it with a realistic amount of data (default 50,000 bank transactions, five
years at 10,000 a year), runs the real Flask application in-process against it and times what a person waits for
against these budgets, which are for old, modest hardware (a NAS or an old laptop):

    front page summary   2 s   (the page and the data it loads)
    report               5 s   (the page and the data it loads; also the bank account page, search and chart)
    tool                10 s   (every menu action that does work: run rules, link transfers, import, ...)

This is not part of ``python -m unittest discover``: it needs PostgreSQL and takes a few minutes. Run it when a change
may affect performance (see rule 10 in CLAUDE.md), for example::

    set PGUSER=postgres
    set PGPASSWORD=<password>
    python tests\\benchmark.py --transactions 50000

It never touches a real environment: it only creates, fills and drops the database named by --database (the name
must contain "benchmark"), using the test-data configuration set from template\\config-sets and no private folder.
Connection details come from the standard PGHOST, PGPORT, PGUSER and PGPASSWORD variables (or the options below).
The exit code is 1 when any benchmark is over its budget, so it can gate a change.
"""
import argparse
import io
import json
import logging
import os
import secrets
import shutil
import statistics
import subprocess
import sys
import time
import types
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable, Optional

import psycopg2

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

logger = logging.getLogger("benchmark")

BUDGETS = {"summary": 2.0, "report": 5.0, "tool": 10.0}
PASSWORD = "benchmark-password"
IMPORT_LINES = 1000
MERCHANTS = ["MCDONALDS", "COUNTDOWN", "NZ POST", "POWER CO", "SPOTIFY", "CAFE LATTE", "PAK N SAVE", "Z ENERGY", "BP 2GO",
             "WAREHOUSE", "BUNNINGS", "MITRE 10", "NETFLIX", "VODAFONE", "SPARK", "CHEMIST WAREHOUSE", "KFC", "SUBWAY",
             "UBER", "AIR NZ", "GYM FIT", "VET CLINIC", "COUNCIL RATES", "INSURANCE CO", "BOOK STORE", "HARDWARE CO",
             "PIZZA HUT", "THE WORKS", "FARMERS", "SUSHI BAR"]
EXPENSE_ACCOUNTS = ["House Expenses", "Other Expense", "Bank Charges"]


@dataclass
class Result:
    """The outcome of one benchmark: its category, the time of each run and whether every request succeeded."""
    name: str
    category: str
    seconds: list = field(default_factory=list)
    error: Optional[str] = None

    @property
    def median(self) -> float:
        """The median run time in seconds (0 when nothing ran)."""
        return statistics.median(self.seconds) if self.seconds else 0.0

    def is_within(self, factor: float) -> bool:
        """
        Whether the benchmark passed: no failed request and the median within its budget.

        Args:
            factor: Multiplies the budget; below 1 demands more headroom, for a faster machine than the target.

        Returns:
            True when it passed.

        Raises:
            None

        Example:
            >>> Result("x", "report", [1.0]).is_within(1.0)
            True
        """
        return self.error is None and self.median <= BUDGETS[self.category] * factor


def connect(database: str, admin: bool = False) -> "psycopg2.extensions.connection":
    """
    Opens a connection with the standard PG* environment variables.

    Args:
        database: The database to connect to.
        admin: True to connect to the maintenance database ``postgres`` instead (to create and drop the benchmark one).

    Returns:
        An open psycopg2 connection.

    Raises:
        psycopg2.Error: If the connection fails.

    Example:
        >>> connect("otm_benchmark").close()
    """
    return psycopg2.connect(dbname="postgres" if admin else database, host=os.environ.get("PGHOST", "localhost"),
                            port=os.environ.get("PGPORT", "5432"), user=os.environ.get("PGUSER", "postgres"),
                            password=os.environ.get("PGPASSWORD"))


def run_psql_file(database: str, path: Path) -> None:
    """
    Runs one SQL script with psql.

    Args:
        database: The database to run it in.
        path: The script.

    Returns:
        None

    Raises:
        RuntimeError: If psql is missing or the script reports an error.

    Example:
        >>> run_psql_file("otm_benchmark", Path("sql/schema/create-schema.sql"))
    """
    psql = shutil.which("psql")
    if psql is None:
        raise RuntimeError("psql was not found on PATH; install the PostgreSQL client tools")
    env = {**os.environ, "PGDATABASE": database}
    completed = subprocess.run([psql, "-q", "-v", "ON_ERROR_STOP=1", "-f", str(path)], env=env, capture_output=True,
                               text=True, check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"{path.name} failed: {completed.stderr.strip()[:400]}")


def create_database(database: str) -> None:
    """
    Drops and recreates the benchmark database, then deploys the SQL under sql/ in deploy.ps1's order.

    Args:
        database: The database name; it must contain "benchmark" so a real database can never be dropped.

    Returns:
        None

    Raises:
        ValueError: If the name does not contain "benchmark".
        RuntimeError: If a script fails.
        psycopg2.Error: If the database cannot be created.

    Example:
        >>> create_database("otm_benchmark")
    """
    if "benchmark" not in database.lower():
        raise ValueError(f"Refusing to use '{database}': the benchmark database name must contain 'benchmark'")
    admin = connect(database, admin=True)
    admin.autocommit = True
    try:
        cursor = admin.cursor()
        cursor.execute(f'drop database if exists "{database}" with (force)')
        cursor.execute(f'create database "{database}"')
        cursor.close()
    finally:
        admin.close()
    sql_root = REPO / "sql"
    run_psql_file(database, sql_root / "schema" / "create-schema.sql")
    for folder in ("tables", "sequence", "views", "functions"):
        for script in sorted((sql_root / folder).glob("*.sql"), key=lambda path: path.name):
            run_psql_file(database, script)


def load_data(database: str, transactions: int) -> None:
    """
    Loads the test-data configuration set and fills the database with transactions, rules, transfers and ledger entries.

    Args:
        database: The benchmark database.
        transactions: How many ordinary bank transactions to create, spread over the cash and card accounts and
            over transactions / 10,000 years ending today.

    Returns:
        None

    Raises:
        psycopg2.Error: If a statement fails.

    Example:
        >>> load_data("otm_benchmark", 50000)
    """
    from otm.config.config_set import apply_config_set, load_config_set

    connection = connect(database)
    cursor = connection.cursor()
    try:
        apply_config_set(connection, load_config_set(REPO / "template" / "config-sets" / "test-data" / "accounts-setup"))
        connection.commit()
        cursor.execute("select a.bank_account_id from bank.account a inner join bank.account_type t "
                       "on t.bank_account_type_id = a.bank_account_type_id where t.bank_account_type <> 'debt' "
                       "order by 1")
        account_ids = [row[0] for row in cursor.fetchall()]
        years = max(1, round(transactions / 10000))
        cursor.execute("""
            insert into bank.transaction (bank_account_friendly_name, bank_account_id, import_identifier, import_datetime,
                transaction_date, processed_date, amount, type, details, particulars, file_sequence)
            select 'benchmark', (%(ids)s::int[])[1 + g %% %(k)s], 1 + g / 400, now(),
                current_date - (g %% (%(days)s)), current_date - (g %% (%(days)s)),
                case when g %% 9 = 0 then (100 + g %% 3000) + (g %% 100) / 100.0
                     else -((5 + g %% 400) + (g %% 100) / 100.0) end,
                case when g %% 9 = 0 then 'CREDIT' else 'DEBIT' end,
                (%(merchants)s::text[])[1 + g %% %(m)s] || ' ' || (g %% 9973), 'ref' || (g %% 50), 1 + g %% 400
            from generate_series(1, %(n)s) g""",
                       {"ids": account_ids, "k": len(account_ids), "days": years * 365, "merchants": MERCHANTS,
                        "m": len(MERCHANTS), "n": transactions})
        cursor.execute("select setval('bank.import_identifier', %s)", (1 + transactions // 400 + 10,))
        for index, merchant in enumerate(MERCHANTS[:20]):
            cursor.execute("select bank.save_import_rule('expense', 'Cash', %s, %s::int2, s_details := %s, "
                           "b_is_deposit := false)", (EXPENSE_ACCOUNTS[index % 3], index % 4, f"%{merchant}%"))
        cursor.execute("select bank.save_import_rule('income', 'Cash', 'Salary', 1::int2, s_details := 'CAFE%%', "
                       "b_is_deposit := true)")
        # The shipped starter rules (about 1,900 wildcard rules), so running the rules is timed with a realistic rule count
        shipped = json.loads((REPO / "template" / "config-sets" / "default-data" / "accounts-setup" / "rules.json")
                             .read_text(encoding="utf-8"))["rules"]
        for rule in shipped:
            if "wildcard" in rule.get("match", {}):
                cursor.execute("select bank.insert_missing_import_rule('expense', 'Cash', 'Other Expense', %s::int2, "
                               "s_wildcard_field := %s::varchar, b_is_deposit := false)",
                               (rule["priority"], rule["match"]["wildcard"]))
        # Transfers between the first two accounts, one side already posted to Cash in Transit, for the transfer linker
        cursor.execute("""
            insert into bank.transaction (bank_account_friendly_name, bank_account_id, import_identifier, import_datetime,
                transaction_date, processed_date, amount, type, details, file_sequence)
            select 'benchmark', (%s::int[])[1 + side], 1, now(), current_date - n, current_date - n,
                case when side = 0 then -(1000 + n) else (1000 + n) end, 'XFER', 'TRANSFER ' || n, n
            from generate_series(1, 400) n cross join generate_series(0, 1) side""", (account_ids[:2],))
        connection.commit()
        cursor.execute("select books.apply_import_rules()")
        connection.commit()
        # Withdrawals the user linked by hand to an account that no rule uses, for the suggested rules page
        cursor.execute("update bank.transaction set manual_account_id = (select account_id from books.account where description = 'House Expenses') "
                       "where amount < 0 and transaction_id % 4 = 0 and (details like 'UBER%%' or details like 'NETFLIX%%' or details like 'SUBWAY%%' "
                       "or details like 'SPOTIFY%%' or details like 'FARMERS%%')")
        connection.commit()
        cursor.execute("select t.transaction_id from bank.transaction t where t.details like 'TRANSFER %%' and t.amount < 0")
        for (transaction_id,) in cursor.fetchall():
            cursor.execute("select books.set_bank_transaction_account(%s::int8, books.get_system_account_id('cash_in_transit'))",
                           (transaction_id,))
        connection.commit()
        cursor.execute("analyze")
        connection.commit()
        cursor.execute("select count(*) from bank.transaction")
        total = cursor.fetchone()[0]
        cursor.execute("select count(*) from books.general_ledger")
        logger.info("Loaded %d bank transactions and %d ledger entries", total, cursor.fetchone()[0])
    finally:
        cursor.close()
        connection.close()


def start_application(database: str):
    """
    Imports the Flask application against the benchmark database and signs in to it.

    The app reads its connection details from a ``connection_strings`` module; one is supplied from the PG*
    variables instead of the private folder.

    Args:
        database: The benchmark database.

    Returns:
        (the Flask test client, the CSRF token of its session).

    Raises:
        RuntimeError: If signing in fails.

    Example:
        >>> client, csrf = start_application("otm_benchmark")
    """
    module = types.ModuleType("connection_strings")
    module.s_databasename = database
    module.s_username = os.environ.get("PGUSER", "postgres")
    module.s_password = os.environ.get("PGPASSWORD", "")
    module.s_host = os.environ.get("PGHOST", "localhost")
    module.n_port = int(os.environ.get("PGPORT", "5432"))
    sys.modules["connection_strings"] = module
    os.environ["OTM_API_PASSWORD"] = PASSWORD
    os.environ["OTM_API_SECRET_KEY"] = secrets.token_urlsafe(48)
    logging.getLogger("otm").setLevel(logging.ERROR)
    from otm.web import app as web

    client = web.app.test_client()
    response = client.post("/login", json={"password": PASSWORD})
    if response.status_code != 200:
        raise RuntimeError(f"Could not sign in to the benchmark application: HTTP {response.status_code}")
    return client, response.get_json()["csrf_token"]


def ofx_file(lines: int) -> bytes:
    """
    Builds an OFX statement of ``lines`` transactions with unique ids, for the import benchmark.

    Args:
        lines: How many transactions the file holds.

    Returns:
        The file's bytes.

    Raises:
        None

    Example:
        >>> ofx_file(2)[:5]
        b'<?xml'
    """
    today = date.today()
    entries = "\n".join(
        f"<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>{today:%Y%m%d}</DTPOSTED><TRNAMT>-{5 + n % 90}.{n % 100:02d}</TRNAMT>"
        f"<FITID>BENCH{n}</FITID><NAME>{MERCHANTS[n % len(MERCHANTS)]}</NAME><MEMO>benchmark</MEMO></STMTTRN>"
        for n in range(lines))
    text = ('<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
            '<?OFX OFXHEADER="200" VERSION="220" SECURITY="NONE" OLDFILEUID="NONE" NEWFILEUID="NONE"?>\n'
            "<OFX><SIGNONMSGSRSV1><SONRS><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>"
            f"<DTSERVER>{today:%Y%m%d}000000</DTSERVER><LANGUAGE>ENG</LANGUAGE></SONRS></SIGNONMSGSRSV1>\n"
            "<BANKMSGSRSV1><STMTTRNRS><TRNUID>1</TRNUID><STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS><STMTRS>"
            "<CURDEF>NZD</CURDEF><BANKACCTFROM><BANKID>00</BANKID><BRANCHID>0000</BRANCHID><ACCTID>0000000-00</ACCTID>"
            f"<ACCTTYPE>CHECKING</ACCTTYPE></BANKACCTFROM>\n<BANKTRANLIST><DTSTART>{today:%Y%m%d}</DTSTART>"
            f"<DTEND>{today:%Y%m%d}</DTEND>\n{entries}\n</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>\n")
    return text.encode("utf-8")


class Runner:
    """Times requests to the in-process application and collects the results."""

    def __init__(self, client, csrf: str, runs: int, account_id: int, month: str) -> None:
        """
        Args:
            client: The Flask test client, signed in.
            csrf: The session's CSRF token.
            runs: How many times each read-only benchmark runs; the median is judged.
            account_id: The bank account with the most transactions, for the account page.
            month: A busy month (YYYY-MM) of that account.

        Returns:
            None

        Raises:
            None

        Example:
            >>> Runner(client, csrf, 3, 1, "2026-01")
        """
        self.client = client
        self.csrf = csrf
        self.runs = runs
        self.account_id = account_id
        self.month = month
        self.results: list[Result] = []

    def call(self, method: str, path: str, **kwargs):
        """
        Makes one request and fails loudly when it is not a success.

        Args:
            method: GET, POST, PUT or DELETE.
            path: The path with its query string.
            **kwargs: Passed on to the test client (json, data).

        Returns:
            The response.

        Raises:
            RuntimeError: If the status is not 200.

        Example:
            >>> runner.call("GET", "/accounts/bank/data-as-at")
        """
        headers = {"X-CSRF-Token": self.csrf} if method != "GET" else {}
        response = self.client.open(path, method=method, headers=headers, **kwargs)
        if response.status_code != 200:
            raise RuntimeError(f"{method} {path} returned HTTP {response.status_code}: {response.get_data(as_text=True)[:200]}")
        return response

    def measure(self, name: str, category: str, steps: Callable[[], None], runs: Optional[int] = None) -> None:
        """
        Times ``steps`` (everything the person waits for, one request after another) ``runs`` times.

        Args:
            name: The benchmark's name.
            category: summary, report or tool, which sets its budget.
            steps: A function making the requests.
            runs: How many times to run it; defaults to the Runner's runs.

        Returns:
            None

        Raises:
            None

        Example:
            >>> runner.measure("Balance sheet", "report", lambda: runner.call("GET", "/reports/balance-sheet"))
        """
        result = Result(name, category)
        for _ in range(runs or self.runs):
            started = time.perf_counter()
            try:
                steps()
            except Exception as error:
                result.error = str(error)
                logger.error("%s failed: %s", name, error)
                break
            result.seconds.append(time.perf_counter() - started)
        self.results.append(result)


def run_benchmarks(runner: Runner, database: str) -> None:
    """
    Runs every benchmark: the front page, the reports and pages, then the tools (which change data, so they go last).

    Args:
        runner: The runner holding the signed-in client.
        database: The benchmark database, used to find the account to import into.

    Returns:
        None

    Raises:
        psycopg2.Error: If looking up the import account fails.

    Example:
        >>> run_benchmarks(runner, "otm_benchmark")
    """
    today = date.today()
    month_end = today.isoformat()
    month_start = today.replace(day=1).isoformat()
    year_start = today.replace(month=1, day=1).isoformat()
    account_id, month = runner.account_id, runner.month

    runner.measure("Front page summary", "summary", lambda: [
        runner.call("GET", "/"), runner.call("GET", "/accounts/bank/data-as-at"),
        runner.call("GET", f"/accounts/books/balances?to={month_end}")])
    runner.measure("Bank accounts summary", "report", lambda: [
        runner.call("GET", "/reports/bank-accounts-summary"), runner.call("GET", "/accounts/bank/balances?include_closed=true")])
    runner.measure("Balance sheet", "report", lambda: [
        runner.call("GET", "/reports/balance-sheet"), runner.call("GET", f"/accounts/books/balances?to={month_end}")])
    runner.measure("Net worth", "report", lambda: [
        runner.call("GET", "/reports/net-worth"), runner.call("GET", f"/accounts/books/balances?to={month_end}")])
    runner.measure("Profit and loss (year to date)", "report", lambda: [
        runner.call("GET", "/reports/profit-and-loss"),
        runner.call("GET", f"/accounts/books/balances?from={year_start}&to={month_end}")])
    runner.measure("Net worth, last 12 months", "report", lambda: [
        runner.call("GET", "/reports/net-worth-trend"),
        runner.call("GET", f"/accounts/books/net-worth-by-month?to={month_end}&months=12")])
    runner.measure("Bank account page (busiest month)", "report", lambda: [
        runner.call("GET", f"/bank-accounts/{account_id}"), runner.call("GET", f"/accounts/bank/{account_id}/transaction-months"),
        runner.call("GET", f"/accounts/bank/{account_id}/transactions?month={month}")])
    runner.measure("Transaction search by description", "report", lambda: [
        runner.call("GET", "/transaction-search"), runner.call("GET", "/accounts/bank/transactions/search?q=mcdonalds&limit=100")])
    runner.measure("Transaction search by amount and dates", "report", lambda: runner.call(
        "GET", f"/accounts/bank/transactions/search?amount_min=50&amount_max=60&from={month_start}&to={month_end}&limit=100"))
    runner.measure("Chart of accounts", "report", lambda: [
        runner.call("GET", "/chart-of-accounts"), runner.call("GET", "/accounts/books/chart")])
    runner.measure("Rules list", "report", lambda: [runner.call("GET", "/rules"), runner.call("GET", "/rules/list")])
    runner.measure("Suggested rules", "report", lambda: [
        runner.call("GET", "/rules/suggestions"), runner.call("GET", "/rules/suggestions/list")])

    # Tools. They change the data, so each runs once, in this order
    rule = {"s_expense_account": "Other Expense", "s_cash_account": "Cash", "n_priority": 9, "b_is_deposit": False,
            "s_details": "%GYM FIT%"}
    runner.measure("Add a rule and run the rules", "tool", lambda: [
        runner.call("POST", "/rules/expense", json=rule), runner.call("POST", "/rules/apply", json={})], runs=1)
    runner.measure("Run rules (nothing changed)", "tool", lambda: runner.call("POST", "/rules/apply", json={}), runs=1)
    runner.measure("Run monthly population", "tool", lambda: runner.call("PUT", "/summary/populate"), runs=1)
    runner.measure("Link matching transfers", "tool", lambda: runner.call("POST", "/accounts/bank/transactions/transfer-links/auto"), runs=1)
    runner.measure("Export configuration", "tool", lambda: runner.call("GET", "/config/export"), runs=1)

    connection = connect(database)
    try:
        cursor = connection.cursor()
        cursor.execute("select bank_account_id from bank.account where description = 'ANZ Current'")
        import_account = cursor.fetchone()[0]
    finally:
        connection.close()
    imported: dict = {}

    def import_file() -> None:
        response = runner.call("POST", f"/accounts/bank/{import_account}/import", data={
            "files": (io.BytesIO(ofx_file(IMPORT_LINES)), "benchmark.ofx")}, content_type="multipart/form-data")
        outcome = response.get_json()["results"][0]
        if outcome["status"] != "imported":
            raise RuntimeError(f"The import did not succeed: {outcome.get('message')}")
        imported["id"] = outcome["import_file_id"]

    runner.measure(f"Import a {IMPORT_LINES}-line OFX file", "tool", import_file, runs=1)
    if "id" in imported:
        runner.measure("Void that import", "tool", lambda: runner.call(
            "POST", f"/accounts/bank/imports/{imported['id']}/void", json={"reason": "benchmark"}), runs=1)


def busiest_account(database: str) -> tuple:
    """
    Finds the bank account with the most transactions and its busiest month.

    Args:
        database: The benchmark database.

    Returns:
        (bank_account_id, "YYYY-MM").

    Raises:
        psycopg2.Error: If the query fails.

    Example:
        >>> busiest_account("otm_benchmark")
        (1, '2026-01')
    """
    connection = connect(database)
    try:
        cursor = connection.cursor()
        cursor.execute("select bank_account_id from bank.transaction group by 1 order by count(*) desc limit 1")
        account_id = cursor.fetchone()[0]
        cursor.execute("select to_char(processed_date, 'YYYY-MM') from bank.transaction where bank_account_id = %s "
                       "group by 1 order by count(*) desc, 1 desc limit 1", (account_id,))
        return account_id, cursor.fetchone()[0]
    finally:
        connection.close()


def report(results: list, factor: float) -> bool:
    """
    Logs the results as a table.

    Args:
        results: The benchmark results.
        factor: The budget factor in use.

    Returns:
        True when every benchmark passed.

    Raises:
        None

    Example:
        >>> report([Result("x", "report", [1.0])], 1.0)
        True
    """
    logger.info("")
    logger.info("%-42s %-8s %8s %8s %8s  %s", "Benchmark", "Kind", "Budget", "Median", "Slowest", "Result")
    passed = True
    for result in results:
        ok = result.is_within(factor)
        passed = passed and ok
        slowest = max(result.seconds) if result.seconds else 0.0
        logger.info("%-42s %-8s %7.1fs %7.2fs %7.2fs  %s", result.name, result.category,
                    BUDGETS[result.category] * factor, result.median, slowest,
                    "PASS" if ok else f"FAIL {result.error or 'over budget'}")
    logger.info("")
    logger.info("%s: %d of %d within budget", "PASS" if passed else "FAIL", sum(r.is_within(factor) for r in results), len(results))
    return passed


def main(argv: Optional[list] = None) -> int:
    """
    Builds the database, runs the benchmarks and reports.

    Args:
        argv: Command line arguments; defaults to sys.argv.

    Returns:
        0 when every benchmark is within budget, 1 when one is over, 2 when the benchmark could not run.

    Raises:
        None

    Example:
        >>> main(["--transactions", "5000"])
        0
    """
    parser = argparse.ArgumentParser(description="Time what a person waits for against the performance budgets.")
    parser.add_argument("--transactions", type=int, default=50000, help="bank transactions to create (default 50000)")
    parser.add_argument("--database", default="otm_benchmark", help="throwaway database; its name must contain 'benchmark'")
    parser.add_argument("--runs", type=int, default=3, help="runs of each read-only benchmark; the median is judged")
    parser.add_argument("--budget-factor", type=float, default=1.0,
                        help="multiplies every budget; use 0.25 on a machine four times faster than the target hardware")
    parser.add_argument("--keep", action="store_true", help="keep the database afterwards, to look at the data")
    parser.add_argument("--host", help="PostgreSQL host (default PGHOST or localhost)")
    parser.add_argument("--port", help="PostgreSQL port (default PGPORT or 5432)")
    parser.add_argument("--user", help="PostgreSQL user (default PGUSER or postgres); the password is read from PGPASSWORD")
    args = parser.parse_args(argv)
    for option, variable in ((args.host, "PGHOST"), (args.port, "PGPORT"), (args.user, "PGUSER")):
        if option:
            os.environ[variable] = option
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)

    try:
        started = time.perf_counter()
        logger.info("Creating '%s' and loading %d transactions (this takes a few minutes)...", args.database, args.transactions)
        create_database(args.database)
        load_data(args.database, args.transactions)
        logger.info("Data ready in %.0f s", time.perf_counter() - started)
        account_id, month = busiest_account(args.database)
        client, csrf = start_application(args.database)
        runner = Runner(client, csrf, args.runs, account_id, month)
        run_benchmarks(runner, args.database)
    except (ValueError, RuntimeError, psycopg2.Error) as error:
        logger.error("The benchmark could not run: %s", error, exc_info=True)
        return 2
    finally:
        if not args.keep:
            try:
                admin = connect(args.database, admin=True)
                admin.autocommit = True
                admin.cursor().execute(f'drop database if exists "{args.database}" with (force)')
                admin.close()
            except psycopg2.Error as error:
                logger.warning("Could not drop %s: %s", args.database, error)
    return 0 if report(runner.results, args.budget_factor) else 1


if __name__ == "__main__":
    sys.exit(main())
