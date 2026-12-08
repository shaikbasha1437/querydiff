"""Value normalisation, comparison with tolerance, and stable formatting.

Every value read from a database is normalised to one of: ``None``, ``int``, ``float``, ``str``
or ``bytes``. Integers and floats are both "numbers": ``1`` and ``1.0`` compare equal, and an
integer-valued float prints like an integer, so the Python and browser builds agree.
"""

from __future__ import annotations

import datetime as _dt
import decimal
import math
import uuid
from typing import Any

NUMBER = "number"
TEXT = "text"
BLOB = "blob"


def normalize(value: Any) -> Any:
    """Map a driver value onto None, int, float, str or bytes."""
    if value is None or isinstance(value, (str, int, float)) and not isinstance(value, bool):
        return value
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, decimal.Decimal):
        if value.is_nan():
            return math.nan
        if value == value.to_integral_value() and abs(value) < 10**15:
            return int(value)
        return float(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        return value.isoformat()
    if isinstance(value, _dt.timedelta):
        return str(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    return str(value)


def type_class(value: Any) -> str | None:
    """The comparison class of a normalised value: number, text, blob, or None for NULL."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return NUMBER
    if isinstance(value, bytes):
        return BLOB
    return TEXT


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def values_equal(a: Any, b: Any, abs_tol: float = 0.0, rel_tol: float = 0.0) -> bool:
    """Equality with numeric tolerance. NULL equals NULL; NaN equals NaN."""
    if a is None or b is None:
        return a is None and b is None
    if is_number(a) and is_number(b):
        if isinstance(a, float) and math.isnan(a) or isinstance(b, float) and math.isnan(b):
            return isinstance(a, float) and math.isnan(a) and isinstance(b, float) and math.isnan(b)
        if a == b:
            return True
        if math.isinf(a) or math.isinf(b):
            return False
        diff = abs(a - b)
        if diff <= abs_tol:
            return True
        return rel_tol > 0 and diff <= rel_tol * max(abs(a), abs(b))
    if type(a) is not type(b):
        return False
    return bool(a == b)


def canonical(value: Any) -> tuple:
    """A hashable form used to group rows and keys. Numbers that are equal map to the same form."""
    if value is None:
        return ("z",)
    if is_number(value):
        if isinstance(value, float):
            if math.isnan(value):
                return ("nan",)
            if value.is_integer() and abs(value) < 2**53:
                return ("n", int(value))
        return ("n", value)
    if isinstance(value, bytes):
        return ("b", value.hex())
    return ("t", value)


def canonical_row(values) -> tuple:
    return tuple(canonical(v) for v in values)


def delta(a: Any, b: Any) -> Any:
    """candidate minus baseline for two finite numbers, otherwise None."""
    if is_number(a) and is_number(b):
        if isinstance(a, float) and not math.isfinite(a):
            return None
        if isinstance(b, float) and not math.isfinite(b):
            return None
        d = b - a
        if isinstance(d, float) and not d.is_integer():
            # drop binary noise such as 179.79999999999995 -> 179.8 (12 significant digits)
            d = float(f"{d:.12g}")
        return d
    return None


def to_json(value: Any) -> Any:
    """A JSON-safe form of a normalised value."""
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        if value.is_integer() and abs(value) < 2**53:
            return int(value)
        return value
    if isinstance(value, bytes):
        return "x'" + value.hex() + "'"
    return value


def _strip_exp(text: str) -> str:
    mantissa, _, exp = text.partition("e")
    if "." in mantissa:
        mantissa = mantissa.rstrip("0").rstrip(".")
    sign = "-" if exp.startswith("-") else "+"
    digits = exp.lstrip("+-").lstrip("0") or "0"
    return f"{mantissa}e{sign}{digits}"


def format_number(value: float) -> str:
    if isinstance(value, int):
        return str(value)
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "Infinity" if value > 0 else "-Infinity"
    if value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    if 1e-4 <= abs(value) < 1e15:
        return repr(value)
    return _strip_exp(f"{value:.6e}")


def format_value(value: Any) -> str:
    """How a value is shown in text, Markdown, HTML and JUnit reports."""
    if value is None:
        return "NULL"
    if is_number(value):
        return format_number(value)
    if isinstance(value, bytes):
        return "x'" + value.hex() + "'"
    return repr_text(value)


def repr_text(value: str) -> str:
    """Quote text so that trailing spaces and empty strings are visible."""
    return "'" + value.replace("'", "''") + "'"
