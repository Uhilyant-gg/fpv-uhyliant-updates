"""Names that come from outside (people, stations, cameras, groups, servers) are plain words.

Two guards, each enough by itself: here (and in the cloud's worker, group.js «clean», and on the group's server) the signs
a name never needs are taken out, and every window shows every text as plain text (PlainText.qml, test_qml_plain_text).
Out go: «<» and «>», control signs, and the invisible signs that turn the direction of the text. «&» stays (a name may
have it; it opens nothing by itself).
"""

from __future__ import annotations

import re

_OUT = re.compile('[\x00-\x1f\x7f-\x9f<>\u200e\u200f\u2028-\u202e\u2066-\u2069\ufeff]')


def plain_name(value, limit=60) -> str:
    """One line of plain words, at most ``limit`` signs."""
    return ' '.join(_OUT.sub('', ' '.join(str(value or '').split())).split())[:limit]


def plain_texts(value, keys=None):
    """The same for every text inside dicts and lists (an answer of names, ids, keys and addresses, none of which has
    such signs), or only for the ``keys`` of the dicts."""
    if isinstance(value, str):
        return _OUT.sub('', value) if keys is None else value
    if isinstance(value, dict):
        if keys is None:
            return {k: plain_texts(v) for k, v in value.items()}
        return {k: _OUT.sub('', v) if k in keys and isinstance(v, str) else v for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain_texts(v, keys) for v in value]
    return value
