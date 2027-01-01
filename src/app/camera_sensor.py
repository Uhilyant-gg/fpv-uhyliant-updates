"""Which camera sensor Uhiles is built for, and whether a camera names another one: one answer for every way of flashing
(the network, the adapter, the programmer)."""

from __future__ import annotations

import re

SENSOR = "imx335"
# A sensor's name is letters with at least two digits, anywhere: imx415, gc4653, os04a10, jxf37. «auto» is none.
NAME = re.compile(r"(?=(?:[a-z]*\d){2})[a-z][a-z0-9]*")


def other(text) -> str:
    """The sensor named here («imx415», «IMX415_mipi») when it is not ours, else "": nothing or «auto» proves nothing."""
    found = NAME.match(str(text or "").strip().lower())
    return found[0] if found and not found[0].startswith(SENSOR) else ""
