"""The station registers its account's cameras in the cloud group by itself (plan «акаунти і групи», step 3;
tools/meet_worker/group.js actions ``camera`` / ``uncamera``).

No button and no list of tasks: at every look the station compares its cameras with the group's cameras in the cloud and
does the one thing that is missing, then looks again. So a camera just prepared, a group just made or joined, cameras
that were there before and everything that could not be sent (no internet, signed out, the station restarted) are the
same case. Only what the comparison cannot tell is kept (cloud-cameras.json next to the server's cameras): which cameras
were in the group, and those forgotten here that still have to leave it.

Whose camera: the account whose station added it (the group server's ``addedNode``); another pilot's camera, seen here
because the group shares it, is never claimed. Which camera: every key it has, the chip first (licences.camera_hashes).

A camera leaves the group when it is taken away here («Прибрати пристрій», «Втрачено», «Видалити»); it stays its
account's, so nobody else can take it. The stock firmware frees it altogether (camera_release). A camera taken out from
elsewhere (another PC, the group's owner) is not put back by itself until it is prepared anew or restored from the
archive.

Flight: nothing waits for this and nothing here touches a camera or a drone; it runs only while the station is idle on
the ground, one call at a time, so a flight that starts stops it.
"""

from __future__ import annotations

import hashlib
import json
import re
import time

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from json_store import read_json_dict, write_json_atomic
from licences import camera_hashes

SOON_MS = 2_000
REFUSED_EVERY_S = 30 * 60  # a refused camera is asked for again (its owner may have freed it), at a start too
BUSY_S = 10 * 60
CAMERAS = '01'  # device_center: network cameras (a USB camera or a controller is nobody's in the cloud)
GONE = ('', 'unknown', 'not found')  # «uncamera»: it is not in the group (any more)
REFUSED = ('owned', 'in group', 'full', 'bad request', 'role')
REFUSED_TEXT = {
    'owned': '«{name}» у хмарі належить іншому акаунту, тому в групу її не додано. Літати можна як завжди; звільнити '
    'її може лише той акаунт.',
    'in group': '«{name}» уже в іншій вашій групі. Приберіть її там («Прибрати пристрій») — і вона сама додасться '
    'сюди. Літати можна як завжди.',
    'full': '«{name}» не вмістилась: у групі вже 100 камер. Приберіть зайву — і ця додасться сама. Літати можна як '
    'завжди.',
}


def name_of(item) -> str:
    """The camera's name as the cloud keeps it (group.js clean)."""
    return re.sub('[\x00-\x1f\x7f]', '', str(item.get('displayName') or item.get('name') or '')).strip()[:40]


def prepared_at(item) -> int:
    prepared = (item.get('openipcIdentity') or {}).get('prepared') or {}
    try:
        return int(prepared.get('at') or 0)
    except (TypeError, ValueError):
        return 0


def trusted(item) -> bool:
    """On the home screen, prepared, with a flash mark of this station or its group: only such a camera is registered."""
    prepared = (item.get('openipcIdentity') or {}).get('prepared') or {}
    return not item.get('archived') and item.get('onboardingState', 'ready') == 'ready' and bool(prepared.get('flash'))


def node_account(group, node) -> str:
    """The account of a station of the group ('' unknown); a station taken off the group is still known."""
    hub = group.get('hub') or {}
    if not node:
        return ''
    if node == hub.get('node'):
        return str(hub.get('account') or '')
    for member in group.get('members') or []:
        if any(s.get('node') == node for s in member.get('stations') or []):
            return str(member.get('id') or '')
    return next((str(r.get('account') or '') for r in group.get('removed') or [] if r.get('node') == node), '')


def is_mine(item, group, adders, own_node='') -> bool:
    """This account added the camera. adders: {camera id: (the station that added it, its pilot's call sign)} as the
    group server says; a camera it has not named yet is ours only when it never came from the server."""
    if item['id'] not in adders:
        return 'groupAddedBy' not in (item.get('openipcIdentity') or {})
    node, callsign = adders[item['id']]
    account = node_account(group, node)
    if account:
        return account == group.get('me')
    if node and node == own_node:
        return True
    same = [m.get('id') for m in group.get('members') or [] if callsign and m.get('callsign') == callsign]
    return same == [group.get('me')]


class CloudCameras(QObject):
    changed = Signal()
    _call = Signal(object)

    def __init__(
        self, group, devices, path, idle=lambda: True, adders=lambda: ({}, ''), releasing=lambda: (), clock=time.time
    ):
        """group: cloud_groups.CloudGroup; adders(): (who added which camera, this station's node); releasing(): the
        keys of cameras on the stock firmware that still wait to be freed (camera_release)."""
        super().__init__()
        self._group, self._devices, self._path = group, devices, path
        self._idle, self._adders, self._releasing, self._clock = idle, adders, releasing, clock
        data = read_json_dict(path)
        cams, leave, refused = data.get('cameras'), data.get('leave'), data.get('refused')
        # {device id: {id, gid, name, version, left, at}}: the cameras this station knows in the group. left: '' in it;
        # 'archived', 'stock' or 'gone' (taken out elsewhere); at: when it was prepared then.
        self._cams = {k: v for k, v in cams.items() if isinstance(v, dict)} if isinstance(cams, dict) else {}
        self._leave = [x for x in leave if isinstance(x, dict)] if isinstance(leave, list) else []
        self._refused = {k: str(v) for k, v in refused.items()} if isinstance(refused, dict) else {}
        self._asked = {}  # device id -> when it was refused (this run)
        self._keys = {}  # device id -> its keys, as last seen here (a deleted camera's record is gone already)
        self._busy, self._dirty, self._wait_until = False, False, 0.0
        self._call.connect(self._run_call)
        self._soon = QTimer(self)
        self._soon.setSingleShot(True)
        self._soon.setInterval(SOON_MS)
        self._soon.timeout.connect(self.look)

    @Slot(object)
    def _run_call(self, fn):
        fn()

    def _save(self):
        try:
            write_json_atomic(self._path, {'cameras': self._cams, 'leave': self._leave, 'refused': self._refused})
        except OSError:
            pass  # compared again at the next start

    # --- what happens on this station -------------------------------------------------------------------------
    @Slot()
    def soon(self):
        """The cameras changed here: a look in a moment."""
        if self._group.gid:
            self._soon.start()

    @Slot(str)
    def forgotten(self, device_id):
        """«Видалити»: the camera leaves the group even if that can be sent only later."""
        entry = self._cams.pop(device_id, None)
        self._refused.pop(device_id, None)
        self._asked.pop(device_id, None)
        if entry and not entry.get('left'):
            self._leave.append({'gid': entry.get('gid', ''), 'id': entry.get('id', '')})
        if entry:
            self._save()
            self.soon()

    def removed_for_all(self, device_id):
        """The group's server took the camera out of the group: out of the cloud's list too, also one of another pilot
        (its own station does that only when it is on again)."""
        group = self._group.group
        keys = self._keys.get(device_id) or []
        cloud = next((str(c.get('id')) for c in group.get('cameras') or [] if str(c.get('id')) in keys), '')
        if not cloud or group.get('role') not in ('owner', 'admin') or any(x.get('id') == cloud for x in self._leave):
            return
        self._leave.append({'gid': self._group.gid, 'id': cloud})
        self._save()
        self.soon()

    def stock_written(self, device_id):
        """The stock firmware is on the camera (any thread): it is not registered again until it is prepared anew."""

        def note():
            item = next((x for x in self._devices.items if x.get('id') == device_id), None)
            entry = self._cams.setdefault(device_id, {})
            entry.update(left='stock', at=prepared_at(item or {}))
            self._refused.pop(device_id, None)
            self._save()
            self.changed.emit()

        self._call.emit(note)

    # --- the look ---------------------------------------------------------------------------------------------
    @Slot()
    def look(self):
        """Do the one thing that is missing in the cloud's group, then look again."""
        group, gid = self._group.group, self._group.gid
        self._keys.update({x['id']: camera_hashes(x)[:8] for x in self._devices.items})
        if self._busy or not gid or not group.get('me') or self._group.offline or self._clock() < self._wait_until:
            return
        if not self._idle():
            return
        before = repr((self._cams, self._leave, self._refused))
        step = self._next(gid, group)
        if repr((self._cams, self._leave, self._refused)) != before:
            self._save()
            self.changed.emit()
        if step is None:
            if self._dirty:
                self._dirty = False
                self._group.refresh()
            return
        self._busy = True
        self._group.camera_call(step['gid'], step['action'], step['body'], lambda e, a: self._finish(step, e, a))

    def _next(self, gid, group):
        # The keys of the cameras in use here: an older record of the same camera (archived, deleted) never takes it out.
        live = {k for x in self._devices.items if trusted(x) for k in camera_hashes(x)[:8]}
        self._leave = [x for x in self._leave if x.get('id') not in live]
        for leave in self._leave:
            return {'gid': leave.get('gid', ''), 'action': 'uncamera', 'body': {'camera': leave.get('id', '')}}
        version, me = int(group.get('version') or 0), group['me']
        manager = group.get('role') in ('owner', 'admin')
        shown = {str(c.get('id')): c for c in group.get('cameras') or []}
        (adders, own_node), releasing = self._adders(), set(self._releasing())
        for item in self._devices.items:
            did, keys = item['id'], camera_hashes(item)[:8]
            if item.get('deviceGroup') != CAMERAS or not keys:
                continue
            entry = self._cams.get(did) or {}
            here = entry.get('gid') == gid
            if here and version < int(entry.get('version') or 0):
                continue  # the copy of the group is older than this station's own change
            cloud = next((shown[k] for k in ([entry.get('id')] if here else []) + keys if k in shown), None)
            tried = self._clock() - self._asked.get(did, float('-inf')) < REFUSED_EVERY_S
            if item.get('archived'):
                if live & set(keys):
                    continue
                if cloud is None:
                    if entry and entry.get('left') != 'stock':
                        entry['left'] = 'archived'
                elif (cloud.get('owner') == me or manager) and not tried:
                    return self._step(did, gid, version, 'uncamera', {'camera': cloud['id']})
                continue
            if not trusted(item) or releasing & set(keys):
                continue
            left, same = entry.get('left', ''), entry.get('at') == prepared_at(item)
            if left == 'stock' and same:
                continue
            if cloud is not None:
                self._refused.pop(did, None)
                if cloud.get('owner') != me:
                    self._cams.pop(did, None)
                    continue
                if not here or left:
                    entry = {'id': cloud['id'], 'gid': gid, 'name': str(cloud.get('name') or ''), 'version': version}
                entry.update(id=cloud['id'], at=prepared_at(item))
                self._cams[did] = entry
                name = name_of(item)
                if name != entry.get('name'):  # renamed here (a name changed on another PC comes here by itself)
                    if name != cloud.get('name') and not tried:
                        return self._step(did, gid, version, 'camera', self._body(keys, name))
                    if name == cloud.get('name'):
                        entry['name'] = name
                continue
            if here and entry and not left:
                entry.update(left='gone', at=prepared_at(item))  # taken out on another PC or by the group's owner
                continue
            if left == 'gone' and here and same:
                continue
            if tried or not is_mine(item, group, adders, own_node):
                continue
            return self._step(did, gid, version, 'camera', self._body(keys, name_of(item)))
        return None

    @staticmethod
    def _body(keys, name):
        return {'camera': keys[0], 'aliases': keys[1:], 'name': name}

    @staticmethod
    def _step(did, gid, version, action, body):
        return {'did': did, 'gid': gid, 'version': version, 'action': action, 'body': body}

    def _finish(self, step, error, answer):
        self._busy = False
        did, action = step.get('did', ''), step['action']
        if action == 'uncamera' and error in GONE and not did:
            self._leave = [
                x for x in self._leave if x.get('id') != step['body']['camera'] or x.get('gid') != step['gid']
            ]
        elif not did and error in REFUSED:
            self._leave = self._leave[1:]  # not this account's to take out: its owner's station does
        elif (action == 'uncamera' and error in GONE) or not error:
            entry = self._cams.setdefault(did, {})
            entry.update(gid=step['gid'], version=int(answer.get('version') or step['version'] + 1))
            entry['id'] = str(answer.get('id') or step['body']['camera'])
            if action == 'uncamera':
                entry['left'] = 'archived'
            else:
                item = next((x for x in self._devices.items if x.get('id') == did), {})
                entry.update(name=step['body']['name'], at=prepared_at(item), left='')
            self._refused.pop(did, None)
        elif error in REFUSED:
            self._asked[did] = self._clock()
            if action == 'camera':
                self._refused[did] = error
        else:
            if error == 'too many':
                self._wait_until = self._clock() + BUSY_S
            return  # no internet, signed out, the cloud busy: the next look (every read of the group) tries again
        self._dirty = True
        self._save()
        self.changed.emit()
        self.look()

    # --- the stations a camera lets in (camera_prepare, a worker thread, the camera's session open) ------------
    def access_sig(self, device_id) -> str:
        """Changes whenever what ``access_for`` gives for this camera may have changed (nothing is asked): the group's
        stations as they said themselves, the group server's key, the camera's own entry. '' = nothing to look at."""
        import camera_peers

        group, gid = self._group.group, self._group.gid
        if not gid or not group.get('me'):
            return 'alone'
        item = next((x for x in self._devices.items if x.get('id') == device_id), None)
        keys = set(camera_hashes(item)[:8]) if item else set()
        cloud = next((c for c in group.get('cameras') or [] if str(c.get('id')) in keys), {})
        said = sorted(
            (str(s.get('node')), str(s.get('wgKey')), str(s.get('ssh')), str(s.get('meet')), str(s.get('address')))
            for m in group.get('members') or []
            for s in m.get('stations') or []
            if camera_peers.knows_direct(s)
        )
        hub = group.get('hub') or {}
        # (the accounts' own keys too: one made anew is written at once, not at the next half-hourly look)
        ways = sorted(str(m.get('an') or '') for m in group.get('members') or [])
        whole = [gid, said, hub.get('node'), hub.get('ssh'), ways]
        whole += [cloud.get('id'), cloud.get('meet'), cloud.get('wg'), cloud.get('address')]
        return hashlib.sha256(json.dumps(whole, sort_keys=True).encode('utf-8')).hexdigest()[:16]

    def access_for(self, device_id, camera_key, box, renew=False, new_word=True) -> dict:
        """What this station writes onto the camera now: {state, stations, hub, word, address, names, ownN}.
                renew: the camera makes its mailbox secret anew with the next word (somebody was taken off it); new_word=False: no
                new word now (the camera has not reached the cloud since the last one). ownN: which of its addresses the group
                gave this station (None: the first, as ever).

                state: «ok» (the cloud's list for a camera of the group), «alone» (in no group: this station is added to what
        the camera has), «wait» (the cloud did not answer, or the camera cannot be told: nothing is written). word: the cloud's one-time word for a camera of THIS account that the cloud has
                not heard from itself yet (it then says the word in its next look, and only so do its key and mailbox get into
                the group). address: the camera's own direct address as the group has it ('' = by the rule). names: {node:
                «call sign · PC»} for what is said to the pilot."""

        group, gid = self._group.group, self._group.gid
        if not gid or not group.get('me'):
            return {'state': 'alone'}
        item = next((x for x in self._devices.items if x.get('id') == device_id), None)
        keys = camera_hashes(item)[:8] if item else []
        if not keys:
            return {'state': 'wait'}
        shown = {str(c.get('id')): c for c in group.get('cameras') or []}
        cloud = next((shown[k] for k in keys if k in shown), None)
        adders, own_node = self._adders()
        mine = cloud.get('owner') == group['me'] if cloud else is_mine(item, group, adders, own_node)
        ask = cloud is None or cloud.get('meet') != box or cloud.get('wg') != camera_key or bool(renew)
        word = ''
        if mine and ask and new_word:
            error, answer = self._group.call_now('camera', dict(self._body(keys, name_of(item)), bind=True), gid)
            if error:
                return {'state': 'wait', 'error': error}
            word = str(answer.get('word') or '')
        if cloud is None:
            # not in the group yet (it comes in when it says the word itself): this station alone for now
            return {'state': 'alone', 'word': word} if word else {'state': 'wait'}
        error, answer = self._group.call_now('access', {'camera': cloud['id']}, gid)
        if error:
            return {'state': 'wait', 'error': error}
        names = {
            str(s.get('node')): ' · '.join(x for x in (str(m.get('callsign') or ''), str(s.get('name') or '')) if x)
            for m in group.get('members') or []
            for s in m.get('stations') or []
        }
        address = str(cloud.get('address') or '') if cloud.get('wg') == camera_key else ''
        return {
            'state': 'ok',
            'stations': list(answer.get('stations') or []),
            'hub': answer.get('hub') or None,
            # whole: every PC of the group said its own key (until then a list only adds to a camera's logins);
            # own: the way back of the camera's own account (its account's key)
            'whole': answer.get('whole') is True,
            'own': [str(x) for x in answer.get('own') or []][:4],
            'word': word,
            'address': address,
            'names': names,
            'ownN': self._own_n(group, own_node),
        }

    def _own_n(self, group, node):
        """Which of its addresses the group gave this PC's station (None: not said, or the first one)."""
        import cloud_groups
        import direct_address

        mine = cloud_groups.my_station(group, node) or {}
        n = direct_address.n_of(str(mine.get('wgKey') or ''), 'station', mine.get('address'))
        return n if n else None

    # --- what is said ------------------------------------------------------------------------------------------
    def state_of(self, device_id) -> str:
        """'in' the group as this account's, 'out' (this account's, in no group now), why it was refused, or ''."""
        device_id = str(device_id or '')
        if device_id in self._refused:
            return self._refused[device_id]
        entry = self._cams.get(device_id)
        if not entry or not entry.get('id'):
            return ''
        return 'out' if entry.get('left') else 'in'

    def notes(self) -> list:
        """A plain line per camera the cloud did not take into the group."""
        names = {
            x['id']: x.get('displayName') or x.get('name') or '' for x in self._devices.items if not x.get('archived')
        }
        return [
            REFUSED_TEXT[c].format(name=names[d]) for d, c in self._refused.items() if d in names and c in REFUSED_TEXT
        ]
