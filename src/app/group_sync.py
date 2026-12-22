"""Keeping this station's cameras and the group server's cameras the same.

Every camera on a group server is seen by every pilot of the group. A change made here is sent to
the server; a change made by another pilot comes from the server. The server keeps the newer one.
What was last agreed with the server is remembered per camera (a fingerprint), so only real
changes travel and a camera is not sent back just because it came from the server.

A deleted camera (bench 2.1.46: it was back after 3-4 s, from the server's copy): RemovedCameras keeps what this
station deleted, the server is asked to remove it for the whole group (group_server.remove_camera) and keeps a note of
it, so no station's old copy brings it back.
"""

from __future__ import annotations

import hashlib
import json
import time

from json_store import read_json_dict, write_json_atomic

COMPARED = ('name', 'type', 'host', 'port', 'connection', 'identity', 'streams', 'links', 'archived')


def fingerprint(record):
    body = {k: record.get(k) for k in COMPARED}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()


ADDRESS_KEYS = ('host', 'port', 'connection', 'streams')
ADDRESS_IDENTITY = ('mac', 'macs')


def own_address(record, own):
    """The server's record of this station's own camera with this station's address, streams and LAN identity."""
    out = dict(record)
    for key in ADDRESS_KEYS:
        if key in own:
            out[key] = own[key]
    identity = dict(record.get('identity') or {}) if isinstance(record.get('identity'), dict) else {}
    mine = own.get('identity') if isinstance(own.get('identity'), dict) else {}
    for key in ADDRESS_IDENTITY:
        if key in mine:
            identity[key] = mine[key]
        else:
            identity.pop(key, None)
    out['identity'] = identity
    return out


ASK = 'ask'  # deleted here; the group's server has not answered yet (asked again at every sync)
GONE = 'gone'  # out of the group
MINE = 'mine'  # only out of this station's list: another pilot's camera, the group keeps it
BACK = 'back'  # added, prepared or restored here again: the group gets it anew


class RemovedCameras:
    """The cameras of this group deleted on this PC, or removed from the group: {camera id: state}, kept on the disk."""

    def __init__(self, path=None):
        self._path = path
        data = read_json_dict(path) if path else {}
        self._cams = {str(k): v for k, v in data.items() if v in (ASK, GONE, MINE, BACK)}

    def get(self, camera_id) -> str:
        return self._cams.get(camera_id, '')

    def ids(self, state) -> list:
        return [k for k, v in self._cams.items() if v == state]

    def set(self, camera_id, state):
        """state '' = nothing is kept about it any more."""
        if self._cams.get(camera_id, '') == state:
            return
        self._cams.pop(camera_id, None)
        if state:
            self._cams[camera_id] = state
        if self._path:
            try:
                write_json_atomic(self._path, self._cams)
            except OSError:
                pass  # kept in memory; written with the next change


class GroupSync:
    def __init__(self, devices, links_for, apply_links, clock=time.time, hold=None, removed=None, flown=None):
        self.devices = devices
        self.links_for = links_for
        self.apply_links = apply_links
        self.clock = clock
        # hold(camera id) -> True: the camera is being flown, its group record waits until the flight is over.
        self.hold = hold or (lambda _id: False)
        self.removed = removed or RemovedCameras()
        # flown(camera id) -> True: somebody of the group flies it: it is not taken away before the landing.
        self.flown = flown or (lambda _id: False)
        self.agreed = {}

    def local_records(self):
        records = []
        for record in self.devices.group_records():
            record['links'] = self.links_for(record['id'])
            records.append(record)
        return records

    def changes(self):
        """Cameras changed here since they were last agreed with the server."""
        out = []
        for record in self.local_records():
            state = self.removed.get(record['id'])
            if state:
                # Deleted, and here again: added, prepared or restored by the pilot. Only found by the search, or
                # kept in the archive: still out of the group.
                ready = (record.get('identity') or {}).get('onboardingState', 'ready') == 'ready'
                if record.get('archived') or not ready:
                    continue
                self.removed.set(record['id'], BACK)
                out.append(dict(record, updatedAt=int(self.clock()), anew=True))
            elif self.agreed.get(record['id']) != fingerprint(record):
                out.append(dict(record, updatedAt=int(self.clock())))
        return out

    def sent(self, record):
        self.agreed[record['id']] = fingerprint(record)
        if self.removed.get(record['id']) == BACK:
            self.removed.set(record['id'], '')

    def drop(self, gone, me=''):
        """The cameras removed from the group (the server's notes: [{id, addedNode}]) leave this station's list too. One this
        station added goes to its archive with its password, never deleted by somebody else's click. → the IDs that left."""
        here = {r['id']: r for r in self.local_records()}
        left = []
        for note in gone or []:
            did = str(note.get('id') or '') if isinstance(note, dict) else ''
            if not did or self.removed.get(did) or did not in here:
                continue
            if self.hold(did) or self.flown(did):
                continue  # after the landing: the server says it again at every sync
            self.removed.set(did, GONE)
            if here[did].get('archived') and me and note.get('addedNode') == me:
                continue
            if me and note.get('addedNode') == me:
                done = self.devices.archive(did, 'group')
            else:
                done = self.devices.drop_from_group(did)
            if done:
                left.append(did)
            else:
                self.removed.set(did, '')  # still here (a flight began just now): at a next sync
        return left

    def apply(self, remote, me=''):
        """Store the server's cameras here; returns the IDs that changed. A camera this station added (``me`` = this
        station's node) keeps its own address, streams and LAN identity whatever the server says (audit B2): the
        server takes them only from this station anyway, and this station's next change wins there."""
        mine_now = {r['id']: r for r in self.local_records()}
        local = {i: fingerprint(r) for i, r in mine_now.items()}
        changed = []
        for record in remote:
            if not isinstance(record, dict) or not record.get('id'):
                continue
            state = self.removed.get(record['id'])
            if state == GONE:
                self.removed.set(record['id'], '')  # the group has it again: another pilot added it anew
            elif state:
                continue  # deleted here, or this station's own new record goes first
            own = mine_now.get(record['id'])
            if me and own is not None and record.get('addedNode') == me:
                record = own_address(record, own)
            if self.hold(record['id']):
                continue  # not marked agreed: the next sync after the flight applies it
            fp = fingerprint(record)
            if local.get(record['id']) == fp:
                self.agreed[record['id']] = fp
                continue
            if self.devices.apply_group_record(record):
                self.apply_links(record['id'], record.get('links') or {})
                changed.append(record['id'])
            mine = {r['id']: r for r in self.local_records()}.get(record['id'])
            self.agreed[record['id']] = fingerprint(mine) if mine else fp
        return changed
