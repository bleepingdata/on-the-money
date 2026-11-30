"""
Module: otm.config.fields
Purpose: Field-level validation helpers shared by the JSON configuration loaders
    (bank-accounts.json and the default-data files).

Every helper raises ValueError with a message that names the entry and field, so a bad
configuration file is rejected before the database is touched.
"""
import json
from datetime import date
from pathlib import Path
from typing import Optional


def text_field(entry: dict, key: str, context: str, max_length: int, required: bool = True) -> Optional[str]:
    """
    Reads a non-blank string field, enforcing the database column length.

    Args:
        entry: The JSON object holding the field.
        key: Field name.
        context: Description of the entry, used in error messages.
        max_length: Longest permitted value.
        required: Whether a missing or blank value is an error.

    Returns:
        The stripped text, or None when the field is optional and absent.

    Raises:
        ValueError: If the field is missing (when required), not text, or too long.

    Example:
        >>> text_field({"name": "cash"}, "name", "type 1", 50)
        'cash'
    """
    value = entry.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ValueError(f"{context}: '{key}' is required.")
        return None
    if not isinstance(value, str):
        raise ValueError(f"{context}: '{key}' must be text.")
    value = value.strip()
    if len(value) > max_length:
        raise ValueError(f"{context}: '{key}' is longer than {max_length} characters.")
    return value


def date_field(entry: dict, key: str, context: str, default: Optional[str] = None) -> date:
    """
    Reads an ISO ``YYYY-MM-DD`` date field, using ``default`` when the field is absent.

    Args:
        entry: The JSON object holding the field.
        key: Field name.
        context: Description of the entry, used in error messages.
        default: ISO date used when the field is absent; None makes the field required.

    Returns:
        The parsed date.

    Raises:
        ValueError: If the field is required and absent, or is not a valid ISO date.

    Example:
        >>> date_field({}, "closeDate", "account", "2099-12-31")
        datetime.date(2099, 12, 31)
    """
    raw = entry.get(key, default)
    if raw is None:
        raise ValueError(f"{context}: '{key}' is required (YYYY-MM-DD).")
    try:
        return date.fromisoformat(str(raw))
    except ValueError as exc:
        raise ValueError(f"{context}: '{key}' must be a date in YYYY-MM-DD format, got '{raw}'.") from exc


def choice_field(value: str, allowed: tuple[str, ...], key: str, context: str) -> str:
    """
    Checks a value against its allowed values.

    Args:
        value: The value read from the file.
        allowed: Permitted values.
        key: Field name, used in error messages.
        context: Description of the entry, used in error messages.

    Returns:
        The value, unchanged.

    Raises:
        ValueError: If the value is not allowed.

    Example:
        >>> choice_field("cash", ("cash", "debt"), "type", "account")
        'cash'
    """
    if value not in allowed:
        raise ValueError(f"{context}: '{key}' must be one of {', '.join(allowed)}, got '{value}'.")
    return value


def read_json_file(path: Path) -> object:
    """
    Reads and decodes a JSON configuration file (a UTF-8 BOM is tolerated).

    Args:
        path: File to read.

    Returns:
        The decoded JSON document.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If the file cannot be read or is not valid JSON. The message names the file.

    Example:
        >>> document = read_json_file(Path("debt-types.json"))
    """
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise FileNotFoundError(f"Configuration file not found: {path}") from None
    except OSError as exc:
        raise ValueError(f"Cannot read '{path}': {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in '{path}': {exc}") from exc
