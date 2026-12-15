"""Number helpers shared by the modules (one copy instead of one per file)."""

import math
from typing import Any


def finite_number(value: Any) -> bool:
    """True for a real int/float (never a bool) that is not NaN or infinite."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


def number_or_none(value):
    """float(value), or None when it is not a number (or is NaN)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None
