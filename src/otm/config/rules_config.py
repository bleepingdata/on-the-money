"""
Module: otm.config.rules_config
Purpose: Loads, validates, applies and exports the ``rules.json`` start-up file of an environment.

The file lives in the environment's private ``accounts-setup`` folder (the rules say how your bank
transactions are categorised, so they are private). Each entry describes one import rule: its
type, priority, the transactions it matches and the accounts it posts to. Like all default data it
is initial data only: a rule is added when no rule matches the same transactions
(see bank.insert_missing_import_rule), and an existing rule is never changed or deleted, so editing
the file never changes a deployed database. Changes to deployed rules are made in the application.

``python -m otm export-config -e <environment>`` writes the rules in the database, with the rest of the
configuration, to a zip file for setting up another environment. See environments/README.md.
"""
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

from otm.config.fields import date_field, read_json_file, text_field

logger = logging.getLogger(__name__)

RULES_FILE_NAME = "rules.json"
DEFAULT_START_DATE = "1900-01-01"
# The built-in placeholder that a rule with no cash account is stored with; posting swaps it for the bank account's own ledger account
ANY_CASH_ACCOUNT = "Cash"
DEFAULT_END_DATE = "2099-12-31"

# The rule kinds used in rules.json and in the web routes, and the import_rule_type each is stored as
KIND_TO_TYPE = {
    "expense": "expense",
    "income": "income",
    "asset-purchase": "asset-purchase",
    "transfer-in": "inter-account-transfer-in",
    "transfer-out": "inter-account-transfer-out",
}
TYPE_TO_KIND = {rule_type: kind for kind, rule_type in KIND_TO_TYPE.items()}
# The direction a rule is limited to when the file does not say (None would mean both directions)
DEFAULT_IS_DEPOSIT = {"expense": False, "income": True, "asset-purchase": False,
                      "transfer-in": True, "transfer-out": False}

# JSON name of each matching field -> (database parameter, longest value)
MATCH_FIELDS = {
    "bankAccount": ("s_bank_account", 50),
    "bankAccountType": ("s_bank_account_type", 50),
    "type": ("s_type", 50),
    "otherPartyAccount": ("s_other_party_bank_account_number", 56),
    "details": ("s_details", 50),
    "particulars": ("s_particulars", 50),
    "code": ("s_code", 50),
    "reference": ("s_reference", 50),
    "ofxName": ("s_ofx_name", 50),
    "ofxMemo": ("s_ofx_memo", 255),
    "wildcard": ("s_wildcard_field", 50),
}
_RULE_KEYS = {"type", "priority", "cashAccount", "account", "startDate", "endDate", "match"}
# JSON name of each matching field -> its column in bank.get_import_rules()
_MATCH_TO_RULE_COLUMN = {
    "bankAccount": "bank_account", "bankAccountType": "bank_account_type", "type": "transaction_type", "otherPartyAccount": "other_party_bank_account_number",
    "details": "details", "particulars": "particulars", "code": "code", "reference": "reference",
    "ofxName": "ofx_name", "ofxMemo": "ofx_memo", "wildcard": "wildcard_field",
}
_MATCH_KEYS = set(MATCH_FIELDS) | {"isDeposit"}
# A rule matches either by wildcard (one pattern tested against the transaction's combined text) or by fields (each
# text field tested on its own), never both. The bank account, type and direction can narrow either kind.
TEXT_FIELD_NAMES = ("details", "particulars", "code", "reference", "ofxName", "ofxMemo")
_MAX_ACCOUNT_LENGTH = 50
_MIN_PRIORITY, _MAX_PRIORITY = -32768, 32767


@dataclass
class RuleConfig:
    """One import rule as declared in ``rules.json``."""
    kind: str
    priority: int
    cash_account: Optional[str]  # None: any, the ledger account of the transaction's own bank account
    account: Optional[str]  # None: a transfer uses the Cash in Transit system account
    start_date: Optional[date]
    end_date: Optional[date]
    is_deposit: Optional[bool]
    match: dict[str, Optional[str]] = field(default_factory=dict)  # database parameter name -> value

    def identity(self) -> tuple:
        """What the rule matches; two rules with the same identity are the same rule."""
        return (self.is_deposit,) + tuple(self.match.get(param) for param, _ in MATCH_FIELDS.values())


def _parse_rule(entry: object, index: int) -> RuleConfig:
    """
    Validates one entry of the ``rules`` list.

    Args:
        entry: The decoded JSON entry.
        index: Its 1-based position, for error messages.

    Returns:
        The rule.

    Raises:
        ValueError: If the entry has an unknown field, a bad value or a missing required field.

    Example:
        >>> _parse_rule({"type": "expense", "cashAccount": "Cash", "account": "Other Expense"}, 1).kind
        'expense'
    """
    context = f"rules[{index}]"
    if not isinstance(entry, dict):
        raise ValueError(f"{context} must be an object.")
    unknown = sorted(set(entry) - _RULE_KEYS)
    if unknown:
        raise ValueError(f"{context}: unknown field(s) {', '.join(unknown)}. Allowed: {', '.join(sorted(_RULE_KEYS))}.")

    kind = text_field(entry, "type", context, 50)
    if kind not in KIND_TO_TYPE:
        raise ValueError(f"{context}: 'type' must be one of {', '.join(KIND_TO_TYPE)}, got '{kind}'.")
    cash_account = text_field(entry, "cashAccount", context, _MAX_ACCOUNT_LENGTH, required=False)
    is_transfer = kind.startswith("transfer")
    account = text_field(entry, "account", context, _MAX_ACCOUNT_LENGTH, required=not is_transfer)

    priority = entry.get("priority", 0)
    if isinstance(priority, bool) or not isinstance(priority, int) or not _MIN_PRIORITY <= priority <= _MAX_PRIORITY:
        raise ValueError(f"{context}: 'priority' must be a whole number from {_MIN_PRIORITY} to {_MAX_PRIORITY}, got '{priority}'.")
    start_date = date_field(entry, "startDate", context, DEFAULT_START_DATE)
    end_date = date_field(entry, "endDate", context, DEFAULT_END_DATE)
    if end_date < start_date:
        raise ValueError(f"{context}: 'endDate' is before 'startDate'.")

    match = entry.get("match", {})
    if not isinstance(match, dict):
        raise ValueError(f"{context}: 'match' must be an object.")
    unknown = sorted(set(match) - _MATCH_KEYS)
    if unknown:
        raise ValueError(f"{context}: unknown match field(s) {', '.join(unknown)}. Allowed: {', '.join(sorted(_MATCH_KEYS))}.")
    parsed_match = {param: text_field(match, name, f"{context} match", length, required=False)
                    for name, (param, length) in MATCH_FIELDS.items()}
    if parsed_match[MATCH_FIELDS["wildcard"][0]] is not None:
        mixed = [name for name in TEXT_FIELD_NAMES if parsed_match[MATCH_FIELDS[name][0]] is not None]
        if mixed:
            raise ValueError(f"{context}: a wildcard rule matches the combined text, so it cannot also match {', '.join(mixed)}; "
                             "use either 'wildcard' or the individual fields.")
    if parsed_match[MATCH_FIELDS["bankAccount"][0]] is not None and parsed_match[MATCH_FIELDS["bankAccountType"][0]] is not None:
        raise ValueError(f"{context}: a rule is limited to one bank account ('bankAccount') or to one bank account type "
                         "('bankAccountType'), not both.")
    if "isDeposit" in match and match["isDeposit"] is not None and not isinstance(match["isDeposit"], bool):
        raise ValueError(f"{context}: match 'isDeposit' must be true, false or null.")
    is_deposit = match["isDeposit"] if "isDeposit" in match else DEFAULT_IS_DEPOSIT[kind]
    if kind == "asset-purchase":
        is_deposit = False

    return RuleConfig(kind, priority, cash_account, account, start_date, end_date, is_deposit, parsed_match)


def parse_rules(data: object) -> list[RuleConfig]:
    """
    Validates the content of rules.json.

    Args:
        data: The decoded JSON document: an object with a ``rules`` list (which may be empty).

    Returns:
        One RuleConfig per entry, in file order.

    Raises:
        ValueError: If the structure is wrong, an entry is invalid, or two entries match exactly the same transactions.

    Example:
        >>> parse_rules({"rules": [{"type": "income", "cashAccount": "Cash", "account": "Salary",
        ...     "match": {"details": "%PAYROLL%"}}]})[0].is_deposit
        True
    """
    entries = data.get("rules") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise ValueError("The file must contain a 'rules' list.")
    rules: list[RuleConfig] = []
    seen: dict[tuple, int] = {}
    for index, entry in enumerate(entries, start=1):
        rule = _parse_rule(entry, index)
        if rule.identity() in seen:
            raise ValueError(f"rules[{index}] matches exactly the same transactions as rules[{seen[rule.identity()]}]; "
                             "merge them or change what one of them matches.")
        seen[rule.identity()] = index
        rules.append(rule)
    return rules


def load_rules(path: Path) -> list[RuleConfig]:
    """
    Reads and validates rules.json.

    Args:
        path: The file, normally ``<privatePath>/accounts-setup/rules.json``.

    Returns:
        The rules.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the file is invalid. The message names the file.

    Example:
        >>> rules = load_rules(Path("accounts-setup/rules.json"))
    """
    document = read_json_file(path)  # its errors already name the file
    try:
        return parse_rules(document)
    except ValueError as exc:
        raise ValueError(f"'{path}': {exc}") from exc


_INSERT_MISSING_RULE_SQL = """
    select bank.insert_missing_import_rule(
        s_import_rule_type := %(rule_type)s::varchar, s_cash_account := %(cash_account)s::varchar,
        s_account := %(account)s::varchar, n_priority := %(priority)s::int2,
        d_start_date := %(start_date)s::date, d_end_date := %(end_date)s::date,
        s_bank_account := %(s_bank_account)s::varchar, b_is_deposit := %(is_deposit)s::boolean,
        s_type := %(s_type)s::varchar,
        s_other_party_bank_account_number := %(s_other_party_bank_account_number)s::varchar,
        s_details := %(s_details)s::varchar, s_particulars := %(s_particulars)s::varchar,
        s_code := %(s_code)s::varchar, s_reference := %(s_reference)s::varchar,
        s_ofx_name := %(s_ofx_name)s::varchar, s_ofx_memo := %(s_ofx_memo)s::varchar,
        s_wildcard_field := %(s_wildcard_field)s::varchar,
        s_bank_account_type := %(s_bank_account_type)s::varchar)
"""


def insert_missing_rules(cursor: "psycopg2.extensions.cursor", rules: list[RuleConfig]) -> int:
    """
    Adds each rule that no existing rule matches the same transactions as. The caller owns the transaction.

    Args:
        cursor: Open psycopg2 cursor; the accounts and bank accounts the rules name must exist.
        rules: Validated rules from parse_rules.

    Returns:
        The number of rules added; the others already had a rule with the same matching criteria.

    Raises:
        psycopg2.DatabaseError: If an account named by a rule does not exist or a statement fails.

    Example:
        >>> added = insert_missing_rules(cursor, load_rules(Path("accounts-setup/rules.json")))
    """
    added = 0
    for rule in rules:
        params = {"rule_type": KIND_TO_TYPE[rule.kind], "cash_account": rule.cash_account, "account": rule.account,
                  "priority": rule.priority, "start_date": rule.start_date, "end_date": rule.end_date,
                  "is_deposit": rule.is_deposit}
        params.update({param: rule.match.get(param) for param, _ in MATCH_FIELDS.values()})
        cursor.execute(_INSERT_MISSING_RULE_SQL, params)
        if cursor.fetchone()[0] is not None:
            added += 1
    return added


def export_rules(cursor: "psycopg2.extensions.cursor") -> tuple[dict, list[str]]:
    """
    Builds the rules.json document from the rules in the database.

    Only the five rule types the application can create are exported, and only when they post a
    single debit and credit. Fields that hold their default are left out, so the file stays short.

    Args:
        cursor: Open psycopg2 cursor.

    Returns:
        (the document, a list of messages naming rules that could not be exported).

    Raises:
        psycopg2.DatabaseError: If a query fails.

    Example:
        >>> document, skipped = export_rules(cursor)
        >>> json.dumps(document, indent=2)  # doctest: +SKIP
    """
    cursor.execute("select a.description from books.system_account sa "
                   "join books.account a on a.account_id = sa.account_id "
                   "where sa.system_account_role = 'cash_in_transit'")
    row = cursor.fetchone()
    transit_account = row[0] if row else None

    cursor.execute("select * from bank.get_import_rules()")
    names = [column[0] for column in cursor.description]
    rules: list[dict] = []
    skipped: list[str] = []
    for values in cursor.fetchall():
        row = dict(zip(names, values))
        kind = TYPE_TO_KIND.get(row["rule_type"])
        if kind is None:
            skipped.append(f"Rule {row['import_rule_id']}: type '{row['rule_type']}' is not supported in rules.json")
            continue
        if row["debit_account_2"] is not None or row["credit_account_2"] is not None:
            skipped.append(f"Rule {row['import_rule_id']}: it posts to more than one debit and credit account")
            continue
        if kind in ("income", "transfer-in"):
            cash_account, account = row["debit_account_1"], row["credit_account_1"]
        else:
            account, cash_account = row["debit_account_1"], row["credit_account_1"]

        rule: dict = {"type": kind, "priority": row["priority"]}
        # The built-in Cash account means any (posting uses the transaction's own bank account), the default, so it is left out
        if cash_account != ANY_CASH_ACCOUNT:
            rule["cashAccount"] = cash_account
        # A transfer's usual Cash in Transit account is the system account, so it is left out
        if not (kind.startswith("transfer") and account == transit_account):
            rule["account"] = account
        if row["start_date"] and row["start_date"].isoformat() != DEFAULT_START_DATE:
            rule["startDate"] = row["start_date"].isoformat()
        if row["end_date"] and row["end_date"].isoformat() != DEFAULT_END_DATE:
            rule["endDate"] = row["end_date"].isoformat()
        match: dict = {}
        if kind != "asset-purchase" and row["is_deposit"] != DEFAULT_IS_DEPOSIT[kind]:
            match["isDeposit"] = row["is_deposit"]
        for name, column in _MATCH_TO_RULE_COLUMN.items():
            # Text fields on a wildcard rule were never used to match, so they are not exported
            if name in TEXT_FIELD_NAMES and row["wildcard_field"] is not None:
                continue
            if row[column] is not None:
                match[name] = row[column]
        if match:
            rule["match"] = match
        rules.append(rule)
    return {"rules": rules}, skipped
