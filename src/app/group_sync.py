"""Keeping this station's cameras and the group server's cameras the same.

Every camera on a group server is seen by every pilot of the group. A change made here is sent to
the server; a change made by another pilot comes from the server. The server keeps the newer one.
What was last agreed with the server is remembered per camera (a fingerprint), so only real
changes travel and a camera is not sent back just because it came from the server.
"""

from __future__ import annotations

import hashlib
import json
import time

COMPARED = ('name', 'type', 'host', 'port', 'connection', 'identity', 'streams', 'links', 'archived')


def fingerprint(record):
    body = {k: record.get(k) for k in COMPARED}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()


class GroupSync:
    def __init__(self, devices, links_for, apply_links, clock=time.time):
        self.devices = devices
        self.links_for = links_for
        self.apply_links = apply_links
        self.clock = clock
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
            if self.agreed.get(record['id']) != fingerprint(record):
                out.append(dict(record, updatedAt=int(self.clock())))
        return out

    def sent(self, record):
        self.agreed[record['id']] = fingerprint(record)

    def apply(self, remote):
        """Store the server's cameras here; returns the IDs that changed."""
        local = {r['id']: fingerprint(r) for r in self.local_records()}
        changed = []
        for record in remote:
            if not isinstance(record, dict) or not record.get('id'):
                continue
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
