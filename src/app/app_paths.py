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

import json
import os
import re
import shutil
import uuid
from pathlib import Path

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
    try:
        data = json.loads(Path(path or REGISTRY).read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_registry(registry, path=None):
    path = Path(path or REGISTRY)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {k: v for k, v in registry.items() if not k.startswith('_')}
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


SERVER_KEYS = ('mode', 'server', 'deviceCount', 'created')


def migrate(registry):
    """Turn the accounts of 2.0.24-2.0.26 (one entry = call sign + server) into accounts with
    servers: entries with the same call sign and e-mail become one account. Returns True if changed."""
    accounts = [a for a in registry.get('accounts') or [] if isinstance(a, dict) and a.get('id')]
    if all('servers' in a for a in accounts):
        return False
    people, by_name = [], {}
    old_active = str(registry.get('active') or MAIN)
    for a in accounts:
        if 'servers' in a:
            people.append(a)
            continue
        key = (str(a.get('callsign', '')).casefold(), str(a.get('email', '')).casefold())
        person = by_name.get(key)
        if person is None:
            person = {
                'id': uuid.uuid4().hex[:12],
                'callsign': a.get('callsign', ''),
                'email': a.get('email', ''),
                'kind': 'local',
                'servers': [],
                'activeServer': a['id'],
                'created': a.get('created', 0),
            }
            by_name[key] = person
            people.append(person)
        person['servers'].append({'id': a['id'], **{k: a[k] for k in SERVER_KEYS if k in a}})
        if a['id'] == old_active:
            person['activeServer'] = a['id']
            registry['active'] = person['id']
    registry['accounts'] = people
    if people and not any(p['id'] == registry.get('active') for p in people):
        registry['active'] = people[0]['id']
    registry['version'] = 2
    return True


def active_person(registry=None):
    registry = read_registry() if registry is None else registry
    people = [a for a in registry.get('accounts') or [] if isinstance(a, dict) and 'servers' in a]
    return next((p for p in people if p.get('id') == registry.get('active')), people[0] if people else None)


def active_id(registry=None):
    """The folder (server) the station works in now."""
    registry = read_registry() if registry is None else registry
    accounts = [a for a in registry.get('accounts') or [] if isinstance(a, dict)]
    if accounts and all('servers' in a for a in accounts):
        person = active_person(registry)
        if person is None:
            return MAIN
        servers = {str(s.get('id')) for s in person.get('servers') or [] if isinstance(s, dict)}
        value = str(person.get('activeServer') or '')
        if value not in servers:
            value = next(iter(sorted(servers)), '') if servers else str(person.get('id') or '')
        return value if ID_RE.fullmatch(value) else MAIN
    value = str(registry.get('active') or MAIN)
    ids = {str(a.get('id')) for a in accounts}
    return value if ID_RE.fullmatch(value) and (value == MAIN or value in ids) else MAIN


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


def settings(account=None):
    from PySide6.QtCore import QSettings

    return QSettings(ORGANIZATION, settings_application(account))


def prepare(path=None, base=None):
    """Bring the registry to accounts with servers and give each account its personal folder,
    filled once from the server it worked on last (copied: the server's own files stay)."""
    path = Path(path or REGISTRY)
    base = Path(base) if base is not None else path.parent
    registry = read_registry(path)
    if migrate(registry):
        write_registry(registry, path)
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
