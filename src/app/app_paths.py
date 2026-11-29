"""Where the station keeps its data, per account.

The station's own files (updates, startup marks, map tiles, look) live in BASE. Each account has
its own folder and its own QSettings: the first account ("main") keeps the folder and settings the
station used before accounts existed, so nothing moves; others live in BASE/accounts/<id>. The
active account is chosen when the program starts (switching accounts restarts it).
"""

import json
import os
import re
from pathlib import Path

BASE = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'FPV-Uhyliant'
REGISTRY = BASE / 'accounts.json'
MAIN = 'main'
ID_RE = re.compile(r'^[a-z0-9]{1,32}$')
ORGANIZATION = 'FPV-Uhyliant'


def read_registry(path=None):
    try:
        data = json.loads(Path(path or REGISTRY).read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def active_id(registry=None):
    registry = read_registry() if registry is None else registry
    value = str(registry.get('active') or MAIN)
    ids = {str(a.get('id')) for a in registry.get('accounts') or [] if isinstance(a, dict)}
    return value if ID_RE.fullmatch(value) and (value == MAIN or value in ids) else MAIN


def account_data(account=None, base=None):
    account = active_id() if account is None else account
    base = Path(base) if base is not None else BASE
    return base if account == MAIN else base / 'accounts' / account


def settings_application(account=None):
    account = active_id() if account is None else account
    return 'FPV-Uhyliant' if account == MAIN else 'FPV-Uhyliant-' + account


def settings(account=None):
    from PySide6.QtCore import QSettings

    return QSettings(ORGANIZATION, settings_application(account))


ACTIVE = active_id()
ACCOUNT_DATA = account_data(ACTIVE)
