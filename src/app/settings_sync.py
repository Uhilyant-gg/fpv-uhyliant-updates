"""Settings that follow a pilot (personal) or belong to the group (shared), kept as files.

Personal: OSD presets, window layouts, controller profiles and actions, map marks.
Group: drone presets and video presets.
The files are sent whole; the newer side wins. Settings that came from the server are written
into the account's folder and take effect after a restart (the station restarts by itself, but
never during a flight).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path

PERSONAL = (
    'osd-presets.json',
    'extra-windows.json',
    'controller-profiles.json',
    'controller-actions.json',
    'map-marks.json',
)
GROUP = ('presets.json', 'video-presets.json')


def valid_content(name, text):
    """True when a settings file from the server can be read by its module (checked before it is
    written: a broken file would reach every station of the pilot or the group)."""
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return False
    if name == 'presets.json':
        from settings_presets import PresetError, validate_state

        try:
            validate_state(value)
        except (PresetError, TypeError, ValueError, KeyError):
            return False
        return True
    from station_backup import _valid_file

    try:
        return bool(_valid_file(name, value))
    except (TypeError, ValueError, KeyError, AttributeError):
        return False


class FileSet:
    def __init__(self, folder, names, state_path, scope, clock=time.time):
        self.folder = Path(folder)
        self.names = names
        self.state_path = Path(state_path)
        self.scope = scope
        self.clock = clock

    def files(self):
        out = {}
        for name in self.names:
            try:
                out[name] = (self.folder / name).read_text(encoding='utf-8')
            except OSError:
                continue
        return out

    @staticmethod
    def fingerprint(files):
        return hashlib.sha256(json.dumps(files, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()

    def _state(self):
        try:
            return json.loads(self.state_path.read_text(encoding='utf-8')).get(self.scope, {})
        except (OSError, ValueError, AttributeError):
            return {}

    def _remember(self, fp, at):
        try:
            data = json.loads(self.state_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        data[self.scope] = {'fp': fp, 'at': at}
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_name(self.state_path.name + '.tmp')
        tmp.write_text(json.dumps(data), encoding='utf-8')
        os.replace(tmp, self.state_path)

    def outgoing(self):
        """The files to send when they changed here since they were last agreed, else None."""
        files = self.files()
        fp = self.fingerprint(files)
        if not files or fp == self._state().get('fp'):
            return None
        return {'files': files, 'at': int(self.clock())}

    def sent(self, blob):
        self._remember(self.fingerprint(blob.get('files') or {}), int(blob.get('at') or 0))

    def incoming(self, blob):
        """Write newer settings from the server; True when files here changed (restart needed)."""
        files = blob.get('files') or {}
        at = int(blob.get('at') or 0)
        if not files or at <= int(self._state().get('at') or 0):
            return False
        fp = self.fingerprint(files)
        if fp == self.fingerprint(self.files()):
            self._remember(fp, at)
            return False
        self.folder.mkdir(parents=True, exist_ok=True)
        changed = False
        for name, content in files.items():
            if name not in self.names:
                continue
            if not isinstance(content, str) or not valid_content(name, content):
                # The file kept here stays; the broken one from the server is not written.
                print(f'[settings_sync] {name} from the server refused: unreadable', file=sys.stderr, flush=True)
                continue
            target = self.folder / name
            try:
                if target.read_text(encoding='utf-8') == content:
                    continue
            except OSError:
                pass
            tmp = self.folder / (name + '.tmp')
            tmp.write_text(content, encoding='utf-8')
            os.replace(tmp, target)
            changed = True
        self._remember(fp, at)
        return changed
