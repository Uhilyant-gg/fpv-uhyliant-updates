"""History of changes by version, in the owner's words, for "Що нового".

The text lives in changelog.json (newest version first, one {version, items} per release); the release workflows
ship it with `--add-data "src/app/changelog.json;."`.
"""

import json
from pathlib import Path

from PySide6.QtCore import Property, QObject

HISTORY = json.loads(Path(__file__).with_name("changelog.json").read_text(encoding="utf-8"))


class Changelog(QObject):
    @Property('QVariantList', constant=True)
    def versions(self):
        return [dict(v, items=list(v['items'])) for v in HISTORY]
