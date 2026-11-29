"""The station's local account: the pilot's call sign and the station name.

Devices on this station belong to this account. Later the account will be synced through the
cloud when the pilot signs in on another PC, and a device can be shared with another pilot; for
now it lives only on this PC (DATA/account.json).
"""

import json
import os
import uuid
from pathlib import Path

from PySide6.QtCore import Property, QObject, Signal, Slot

MAX_LEN = 40


def _clean(value):
    text = ' '.join(str(value or '').split())
    return text[:MAX_LEN]


class AccountRuntime(QObject):
    changed = Signal()

    def __init__(self, path, devices=None, parent=None):
        super().__init__(parent)
        self._path = Path(path)
        self._devices = devices
        self._data = self._load()
        if devices is not None and getattr(devices, 'changed', None) is not None:
            devices.changed.connect(self.changed)

    def _load(self):
        try:
            data = json.loads(self._path.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError):
            data = {}
        if not data.get('id'):
            data['id'] = uuid.uuid4().hex
        data['callsign'] = _clean(data.get('callsign'))
        data['stationName'] = _clean(data.get('stationName'))
        return data

    def _save(self):
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_name(self._path.name + '.tmp')
            tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=1), encoding='utf-8')
            os.replace(tmp, self._path)
            return True
        except OSError:
            return False

    @Property(str, notify=changed)
    def callsign(self):
        return self._data['callsign']

    @Property(str, notify=changed)
    def stationName(self):
        return self._data['stationName']

    @Property(str, notify=changed)
    def displayName(self):
        return self._data['callsign'] or 'Пілот'

    @Property(int, notify=changed)
    def deviceCount(self):
        items = getattr(self._devices, 'items', None) or []
        return sum(1 for x in items if not x.get('archived'))

    @Property(bool, constant=True)
    def cloudAvailable(self):
        return False

    @Slot(str, str, result=bool)
    def save(self, callsign, station_name):
        self._data['callsign'] = _clean(callsign)
        self._data['stationName'] = _clean(station_name)
        ok = self._save()
        self.changed.emit()
        return ok
