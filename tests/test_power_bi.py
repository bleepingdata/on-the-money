"""Keep the Power BI report in step with the database views and free of environment specific data (no database needed)."""

import json
import re
import unittest
from pathlib import Path
from typing import Any, Dict, Iterator, List, Set, Tuple

_ROOT = Path(__file__).resolve().parent.parent
_MODEL = _ROOT / "power-bi" / "on-the-money.SemanticModel" / "model.bim"
_REPORT = _ROOT / "power-bi" / "on-the-money.Report" / "report.json"
_SOURCE = re.compile(r'Schema="(\w+)",Item="(\w+)"')
_IP_ADDRESS = re.compile(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")
_PLACEHOLDER_PARAMETERS = {"Server": '"localhost"', "Database": '"onthemoney"'}


def _load_model() -> Dict[str, Any]:
    """
    Load the semantic model.

    Args:
        None

    Returns:
        Dict[str, Any]: The parsed model.bim.

    Raises:
        OSError: If the file cannot be read.
        ValueError: If the file is not valid JSON.

    Example:
        >>> _load_model()["model"]["tables"][0]["name"]
        'dimension account'
    """
    return json.loads(_MODEL.read_text(encoding="utf-8"))


def _source_objects(model: Dict[str, Any]) -> Iterator[Tuple[str, Dict[str, Any], str, str]]:
    """
    Yield each imported table with the database object (schema, name) its Power Query reads.

    Args:
        model (Dict[str, Any]): The parsed model.bim.

    Returns:
        Iterator[Tuple[str, Dict[str, Any], str, str]]: Table name, table, schema and object name.

    Raises:
        None

    Example:
        >>> next(_source_objects(_load_model()))[2:]
        ('dimension', 'account')
    """
    for table in model["model"]["tables"]:
        for partition in table.get("partitions", []):
            expression = partition["source"]["expression"]
            text = "\n".join(expression) if isinstance(expression, list) else expression
            match = _SOURCE.search(text)
            if match:
                yield table["name"], table, match.group(1), match.group(2)


def _sql_for(schema: str, name: str) -> str:
    """
    Return the CREATE script text of a view or table, whatever its numeric prefix.

    Args:
        schema (str): Database schema, for example `fact`.
        name (str): View or table name, for example `account_balance`.

    Returns:
        str: The script text, or an empty string when no script creates it.

    Raises:
        OSError: If a script cannot be read.

    Example:
        >>> "account_id" in _sql_for("fact", "account_balance")
        True
    """
    for folder in ("views", "tables"):
        for path in (_ROOT / "sql" / folder).glob("*_{}.{}.sql".format(schema, name)):
            return path.read_text(encoding="utf-8")
    return ""


def _entities(value: Any) -> Iterator[str]:
    """
    Yield every table name (`Entity`) a report refers to, including JSON that is stored inside strings.

    Args:
        value (Any): A parsed JSON value, or a string that may itself hold JSON.

    Returns:
        Iterator[str]: Table names used by visuals and filters.

    Raises:
        None

    Example:
        >>> list(_entities({"From": [{"Entity": "dimension dates"}]}))
        ['dimension dates']
    """
    if isinstance(value, str):
        if value[:1] in "{[":
            try:
                yield from _entities(json.loads(value))
            except ValueError:
                return
    elif isinstance(value, dict):
        for key, item in value.items():
            if key == "Entity" and isinstance(item, str):
                yield item
            else:
                yield from _entities(item)
    elif isinstance(value, list):
        for item in value:
            yield from _entities(item)


class PowerBiCompatibilityTests(unittest.TestCase):
    """
    Check the Power BI project against the SQL views and for environment specific values.

    Example:
        >>> # python -m unittest discover -s tests -p test_power_bi.py
    """

    def test_every_imported_view_exists_in_sql(self) -> None:
        """A renamed or dropped view must be changed in the model in the same change."""
        missing: List[str] = []
        for table_name, _table, schema, name in _source_objects(_load_model()):
            if not _sql_for(schema, name):
                missing.append("{} reads {}.{}".format(table_name, schema, name))
        self.assertEqual([], missing, "Power BI tables read database objects that sql/ does not create")

    def test_model_columns_are_in_the_view(self) -> None:
        """A column dropped or renamed in a view must be dropped or renamed in the model."""
        missing: List[str] = []
        for table_name, table, schema, name in _source_objects(_load_model()):
            sql = _sql_for(schema, name)
            for column in table.get("columns", []):
                source_column = column.get("sourceColumn")
                if column.get("type") or not source_column:
                    continue
                if not re.search(r"\b{}\b".format(re.escape(source_column)), sql):
                    missing.append("{}.{} is not in {}.{}".format(table_name, source_column, schema, name))
        self.assertEqual([], missing)

    def test_report_only_uses_model_tables(self) -> None:
        """Visuals and filters must not refer to a table the model no longer has."""
        tables: Set[str] = {table["name"] for table in _load_model()["model"]["tables"]}
        used = set(_entities(json.loads(_REPORT.read_text(encoding="utf-8"))))
        self.assertEqual(set(), used - tables)

    def test_connection_parameters_are_placeholders(self) -> None:
        """Saving the parameters in Power BI Desktop writes your server into the model: do not commit that."""
        expressions = {item["name"]: item["expression"] for item in _load_model()["model"].get("expressions", [])}
        for name, placeholder in _PLACEHOLDER_PARAMETERS.items():
            self.assertTrue(expressions.get(name, "").startswith(placeholder),
                            "{} must keep its placeholder default {} in model.bim".format(name, placeholder))

    def test_no_ip_addresses_in_power_bi_files(self) -> None:
        """Server addresses must not be committed; custom visual bundles are third-party code and skipped."""
        found: List[str] = []
        for path in (_ROOT / "power-bi").rglob("*"):
            if not path.is_file() or path.name.endswith(".pbiviz.json") or path.suffix == ".abf":
                continue
            if _IP_ADDRESS.search(path.read_text(encoding="utf-8", errors="ignore")):
                found.append(str(path.relative_to(_ROOT)))
        self.assertEqual([], found)


if __name__ == "__main__":
    unittest.main()
