"""Where the station keeps its data: per account (the pilot) and per server of that account.

The station's own files (updates, startup marks, map tiles, look) live in BASE.

An account is a pilot: call sign, e-mail, password and personal settings (OSD, windows, controller,
map marks), kept in BASE/people/<account>. Each account has its own list of servers (working
locally, the own group server or a joined one); the cameras and the server's settings live in the
server's folder with its own QSettings. The first server ("main") keeps the folder and settings the
station used before accounts existed, so nothing moves; others live in BASE/accounts/<id>. An account
without servers works in its own empty folder until a server is added.

The active account and server are chosen when the program starts (switching restarts it).
"""

import os
import re
import shutil
from pathlib import Path
from json_store import read_json_dict, write_json_atomic

BASE = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'FPV-Uhyliant'
REGISTRY = BASE / 'accounts.json'
MAIN = 'main'
ID_RE = re.compile(r'^[a-z0-9]{1,32}$')
ORGANIZATION = 'FPV-Uhyliant'
# Settings of the pilot (they go with the account, whichever server it works on).
PERSONAL_FILES = (
    'osd-presets.json',
    'extra-windows.json',
    'controller-profiles.json',
    'controller-actions.json',
    'map-marks.json',
)


def read_registry(path=None):
    return read_json_dict(path or REGISTRY)


def write_registry(registry, path=None):
    path = Path(path or REGISTRY)
    data = {k: v for k, v in registry.items() if not k.startswith('_')}
    write_json_atomic(path, data, ensure_ascii=False, indent=1)


def active_person(registry=None):
    registry = read_registry() if registry is None else registry
    people = [a for a in registry.get('accounts') or [] if isinstance(a, dict) and 'servers' in a]
    return next((p for p in people if p.get('id') == registry.get('active')), people[0] if people else None)


def active_id(registry=None):
    """The folder (server) the station works in now."""
    registry = read_registry() if registry is None else registry
    person = active_person(registry)
    if person is None:
        return MAIN
    servers = {str(s.get('id')) for s in person.get('servers') or [] if isinstance(s, dict)}
    value = str(person.get('activeServer') or '')
    if value not in servers:
        value = next(iter(sorted(servers)), '') if servers else str(person.get('id') or '')
    return value if ID_RE.fullmatch(value) else MAIN


def account_data(account=None, base=None):
    """The folder of a server (or of an account without servers)."""
    account = active_id() if account is None else account
    base = Path(base) if base is not None else BASE
    return base if account == MAIN else base / 'accounts' / account


def personal_data(person_id, base=None):
    base = Path(base) if base is not None else BASE
    return base / 'people' / person_id


def settings_application(account=None):
    account = active_id() if account is None else account
    return 'FPV-Uhyliant' if account == MAIN else 'FPV-Uhyliant-' + account


def user_folder(kind):
    """«Documents» or «Videos» of the pilot as Windows says (it may be in OneDrive); None: not known. In a test
    (real_data_guard.py): inside its temporary folder."""
    test = os.environ.get('UH_TEST_DATA')
    if test:
        return Path(test) / kind
    from PySide6.QtCore import QStandardPaths

    where = {'Documents': QStandardPaths.DocumentsLocation, 'Videos': QStandardPaths.MoviesLocation}[kind]
    path = QStandardPaths.writableLocation(where)
    return Path(path) if path else None


def settings(account=None):
    from PySide6.QtCore import QSettings

    test = os.environ.get('UH_TEST_DATA')
    if test:  # never Windows' registry: the settings of the station installed on this computer
        return QSettings(str(Path(test) / 'settings' / (settings_application(account) + '.ini')), QSettings.IniFormat)
    return QSettings(ORGANIZATION, settings_application(account))


def prepare(path=None, base=None):
    """Give each account its personal folder, filled once from the server it worked on last (copied: the
    server's own files stay)."""
    path = Path(path or REGISTRY)
    base = Path(base) if base is not None else path.parent
    registry = read_registry(path)
    for person in registry.get('accounts') or []:
        if not isinstance(person, dict) or not ID_RE.fullmatch(str(person.get('id', ''))):
            continue
        folder = personal_data(person['id'], base)
        if folder.exists():
            continue
        source = account_data(str(person.get('activeServer') or MAIN), base)
        folder.mkdir(parents=True, exist_ok=True)
        for name in PERSONAL_FILES:
            if (source / name).is_file():
                shutil.copy2(source / name, folder / name)
    return registry


try:
    _REGISTRY = prepare()
except OSError:
    _REGISTRY = read_registry()
ACTIVE = active_id(_REGISTRY)
ACCOUNT_DATA = account_data(ACTIVE)
_PERSON = active_person(_REGISTRY)
PERSONAL_DATA = (
    personal_data(_PERSON['id']) if _PERSON and ID_RE.fullmatch(str(_PERSON.get('id', ''))) else ACCOUNT_DATA
)
