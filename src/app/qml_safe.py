"""Values handed to QML as QVariantMap / QVariantList must fit Qt's types.

PySide turns a Python int into a 64-bit Qt integer; an int outside the signed 64-bit range raises OverflowError
inside Qt's property read, and under a QML binding that error left the station broken until it closed (2.0.65,
a Starlink dish's counter, 2026-12-08). ``plain`` turns such ints into float (JS numbers are doubles anyway) and
walks dicts, lists and tuples; everything else is returned as it is.
"""

from __future__ import annotations

INT64_MIN = -(2**63)
INT64_MAX = 2**63 - 1


def plain(value):
    """``value`` with every int outside the signed 64-bit range turned into float (recursively)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value if INT64_MIN <= value <= INT64_MAX else float(value)
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value
