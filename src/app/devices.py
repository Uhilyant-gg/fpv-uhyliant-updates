import json, queue, sqlite3, threading, time, uuid
from contextlib import closing, contextmanager
from PySide6.QtCore import QObject, Property, Signal, Slot
from camera_identity import normalize_chip, normalize_mac
from device_center import device_center_fields
import json_store
import station_db
import thread_start


def camera_code(did):
    """The camera's ID for people: set when the camera is added, the same on every station of a
    group (it comes from the stored id) and never changed."""
    return str(did or '')[:6].upper()


def auto_name(name, host=''):
    """A name the station made up (\"OpenIPC 192.168.1.10\"): not the pilot's, so the ID is shown."""
    name = str(name or '').strip()
    return not name or name in ('OpenIPC ' + str(host), 'Камера ' + str(host))


def display_name(name, did):
    return str(name or '').strip() or camera_code(did)


def seen_text(at, address='', now=None):
    """«Не в мережі · востаннє бачили 14:32 за адресою 192.168.1.10»; the date only when not today."""
    at = int(at or 0)
    if at <= 0:
        return 'Не в мережі · ще не бачили'
    seen = time.localtime(at)
    today = time.localtime(time.time() if now is None else now)
    when = time.strftime('%H:%M', seen)
    if seen.tm_year != today.tm_year:
        when = time.strftime('%d.%m.%Y %H:%M', seen)
    elif seen.tm_yday != today.tm_yday:
        when = time.strftime('%d.%m %H:%M', seen)
    address = str(address or '').strip()
    return 'Не в мережі · востаннє бачили ' + when + (' за адресою ' + address if address else '')


# A camera seen again within this time is not written to disk again (the probes run every few seconds).
SEEN_WRITE_S = 60


from app_paths import ACCOUNT_DATA as DATA  # noqa: E402


class _DiskWriter:
    """Small writes off the screen's thread, one at a time in order (Тести 2.1.3: «Почати політ» stood 1.0 s in
    noteSeen's UPDATE while the disk was slow). A daemon thread, started at the first write."""

    def __init__(self, name):
        self._name = name
        self._jobs = queue.Queue()
        self._thread = None
        self._lock = threading.Lock()

    def put(self, job):
        with self._lock:
            if not thread_start.up(self._thread):
                self._thread = threading.Thread(target=self._loop, name=self._name, daemon=True)
                thread_start.start(self._thread)
        self._jobs.put(job)

    def _loop(self):
        while True:
            job = self._jobs.get()
            try:
                job()
            except Exception:  # noqa: BLE001 - a lost «last seen» is no reason to stop the station
                pass
            finally:
                self._jobs.task_done()

    def flush(self):
        """Waits until every queued write is done (tests, the end of a run)."""
        self._jobs.join()


DB = DATA / 'station.db'


def valid_host(v):
    import ipaddress

    try:
        a = ipaddress.ip_address(v)
        return not (a.is_unspecified or a.is_multicast or a.is_loopback)
    except ValueError:
        return False


def interfaces():
    """This PC's IPv4 addresses with their real networks (the adapter's own mask: audit 2.1.48, U5 — every network was
    taken for a /24, so on a /23…/16 a camera in another part was never looked for). No mask known → /24."""
    import socket, ipaddress

    out = []
    try:
        import pc_adapters

        for adapter in pc_adapters.read():
            for address, mask in adapter.ipv4:
                if not adapter.up or not valid_host(address):
                    continue
                try:
                    network = ipaddress.ip_network(f"{address}/{mask or 24}", strict=False)
                except ValueError:
                    network = ipaddress.ip_network(address + '/24', strict=False)
                out.append({'name': address, 'address': address, 'network': str(network)})
    except Exception:  # noqa: BLE001 - no adapter list: the addresses the host name gives, as before
        out = []
    if out:
        return out
    try:
        for _, _, _, _, sa in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = sa[0]
            if valid_host(ip):
                out.append({'name': ip, 'address': ip, 'network': str(ipaddress.ip_network(ip + '/24', strict=False))})
    except OSError:
        pass
    return out


def _but_when_looked(identity):
    """A camera's record without the time its stations were looked at (camera_prepare._peers_step)."""
    prepared = dict(identity.get('prepared') or {})
    if isinstance(prepared.get('peers'), dict):
        prepared['peers'] = {k: v for k, v in prepared['peers'].items() if k != 'at'}
    return dict(identity, prepared=prepared)


# Not news of the list: which camera flies is told by activeId and activeName, when one was seen last is asked for
# (seenAt), and it is another number at every look.
_TOLD_APART = ('active', 'lastObservedAt', 'lastSeenAddress')


class Devices(QObject):
    # For the station's own parts: something about the cameras was read again. The screen listens to the next three, sent
    # only for what differs (_tell): «Почати політ» and «Вийти» change which camera flies, not the list, and every
    # «changed» built all cards of the home screen anew (17-29 ms of the screen's thread).
    changed = Signal()
    itemsChanged = Signal()
    activeChanged = Signal()
    listedStreamsChanged = Signal()
    streamsChanged = Signal()
    discoveryChanged = Signal()
    deviceAdded = Signal()
    deviceUpdated = Signal()
    deviceRemoved = Signal()
    # «Архів пристроїв» → «Видалити»: the station forgets the camera completely (owner, 2026-12-05, option «Б»):
    # every store keyed by its id drops it (main.py wires them).
    deviceForgotten = Signal(str)
    flown = staticmethod(lambda _did: '')  # who flies this camera now (startup: this station's flight, the group's)
    deviceListRestored = Signal()

    def __init__(self):
        super().__init__()
        DATA.mkdir(parents=True, exist_ok=True)
        self._items = []
        self._streams = []
        self._active = ''
        self._discovered = []
        self._seen = {}
        self._seen_stored = {}
        self._seen_writer = _DiskWriter('devices-seen')
        # Who moves a camera to the archive (owner, 2026-12-05): {'by': the pilot's name, 'pc': this PC's name}.
        self.archive_author = lambda: {}
        self._scanning = False
        self._stage = ''
        self._status = ''
        self._pd = 0
        self._pt = 0
        self._found = 0
        self._worker = None
        self._before_critical_change = None
        # A missing, empty or damaged station.db never stops the start (audit 2.1.48, S3): the damaged file is set
        # aside and the last good copy takes its place. `storage` says how the file was found (station_db).
        self._db = DB
        self.storage, self._db = station_db.open_checked(DB, self._open)
        # What the screen was told last (_tell).
        self._told_items, self._told_streams = self._items, self._streams
        self._told_active = (self.activeId, self.activeName)
        if self.storage == 'ok':
            # The last good copy, made here at the start beside the read above (a few ms for this small file): in a
            # thread it could meet the first write of the session.
            station_db.save_good(self._db)

    def _open(self, path):
        self._db = path
        self._init()
        self._load()

    @Property(str, constant=True)
    def storageNotice(self):
        """What the pilot is told once when the list of cameras had to be put back ('' = nothing happened)."""
        return ' '.join(x for x in (station_db.notice(self.storage), json_store.notice()) if x)

    def cloud_unsynced(self):
        """True until the cloud sync has seen that this file was new, restored or emptied: what it lacks is not the
        pilot's deletion (S2)."""
        return station_db.unsynced(DB)

    def cloud_synced(self):
        station_db.synced(DB)

    def setBackupGuard(self, guard):
        self._before_critical_change = guard

    def _protect_change(self):
        return self._before_critical_change is None or self._before_critical_change()

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self._db)) as connection:
            with connection:
                yield connection

    def _init(self):
        with self._connect() as d:
            d.execute(
                'CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY,name TEXT NOT NULL,type TEXT NOT NULL,host TEXT NOT NULL,port INTEGER NOT NULL,connection TEXT NOT NULL,notes TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 0,identity_json TEXT NOT NULL DEFAULT "{}",last_observed_at INTEGER NOT NULL DEFAULT 0)'
            )
            cols = {row[1] for row in d.execute('PRAGMA table_info(devices)')}
            if 'active' not in cols:
                d.execute('ALTER TABLE devices ADD COLUMN active INTEGER NOT NULL DEFAULT 0')
            if 'identity_json' not in cols:
                d.execute('ALTER TABLE devices ADD COLUMN identity_json TEXT NOT NULL DEFAULT "{}"')
            if 'last_observed_at' not in cols:
                d.execute('ALTER TABLE devices ADD COLUMN last_observed_at INTEGER NOT NULL DEFAULT 0')
            if 'archived_at' not in cols:
                d.execute('ALTER TABLE devices ADD COLUMN archived_at INTEGER NOT NULL DEFAULT 0')
            if 'last_seen_address' not in cols:
                d.execute("ALTER TABLE devices ADD COLUMN last_seen_address TEXT NOT NULL DEFAULT ''")
            d.execute(
                'CREATE TABLE IF NOT EXISTS streams(id TEXT PRIMARY KEY,device_id TEXT NOT NULL,name TEXT NOT NULL,kind TEXT NOT NULL,port INTEGER NOT NULL,path TEXT NOT NULL,protocol TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1)'
            )

    def _load(self):
        """Reads the list again; the old one is there until the new one is whole: the controls' thread asks activeId for
        every frame (camera_agent._frames_allowed)."""
        with self._connect() as d:
            # Names the station made up are not names: such cameras show their ID.
            d.execute("UPDATE devices SET name='' WHERE name='OpenIPC '||host OR name='Камера '||host")
            rows = d.execute(
                'SELECT id,name,type,host,port,connection,notes,active,identity_json,last_observed_at,archived_at,last_seen_address FROM devices ORDER BY name'
            ).fetchall()
            srows = d.execute(
                'SELECT id,device_id,name,kind,port,path,protocol,enabled FROM streams ORDER BY name'
            ).fetchall()
        items, active = [], ''
        for r in rows:
            try:
                identity = json.loads(r[8]) if r[8] else {}
            except ValueError:
                identity = {}
            running = identity.pop('firmwareNow', '')  # what the camera itself said last (note_firmware)
            if running:
                identity['firmware'] = running
            onboarding_state = str(identity.get('onboardingState') or 'ready')
            item = {
                'id': r[0],
                'name': r[1],
                'type': r[2],
                'host': r[3],
                'port': r[4],
                'connection': r[5],
                'notes': r[6],
                'active': bool(r[7]),
                'openipcIdentity': identity,
                'onboardingState': onboarding_state,
                'lastObservedAt': r[9],
                'lastSeenAddress': r[11],
                'archived': bool(r[10]),
                'archivedAt': r[10],
                'archiveInfo': dict(identity.get('archive') or {}) if r[10] else {},
                'lost': bool(r[10]) and (identity.get('archive') or {}).get('reason') == 'lost',
                'addedBy': str(identity.get('groupAddedBy') or ''),
                'code': camera_code(r[0]),
                'displayName': display_name(r[1], r[0]),
            }
            item.update(device_center_fields(item))
            items.append(item)
            if item['active']:
                active = item['id']
        items.sort(key=lambda item: (item['deviceGroup'], item['displayName'].casefold()))
        # A camera named first by another station keeps that station's id (one drone = one ID): its short code may
        # then match one already here. Said on the ⚙, never renamed silently.
        for item in items:
            twin = next(
                (x for x in items if x is not item and x['code'] == item['code'] and x['deviceGroup'] == '01'),
                None,
            )
            item['codeClash'] = twin['displayName'] if twin and item['deviceGroup'] == '01' else ''
        self._streams = [
            {
                'id': r[0],
                'device_id': r[1],
                'name': r[2],
                'kind': r[3],
                'port': r[4],
                'path': r[5],
                'protocol': r[6],
                'enabled': bool(r[7]),
            }
            for r in srows
        ]
        self._items, self._active = items, active

    def _tell(self):
        """The cameras were read again. What is the same for the screen stays silent there."""
        self.changed.emit()
        if self._screen_items(self._items) != self._screen_items(self._told_items):
            self._told_items = self._items
            self.itemsChanged.emit()
        active = (self.activeId, self.activeName)
        if active != self._told_active:
            self._told_active = active
            self.activeChanged.emit()

    def _tell_streams(self):
        self.streamsChanged.emit()
        if self._streams != self._told_streams:
            self._told_streams = self._streams
            self.listedStreamsChanged.emit()

    @staticmethod
    def _screen_items(items):
        return [{k: v for k, v in x.items() if k not in _TOLD_APART} for x in items]

    def _in_flight(self, did) -> bool:
        """Its flight screen is open. Only the pilot ends that («Вийти», another camera, «Втрачено»): leaving ends the
        controls at once, armed or not (camera_agent._leave_control), so nothing else takes the record away or
        changes its id in the air: not the ⚙, the group, another PC, a search or a preparation begun before the flight. What
        would do so is refused here and comes again after the flight, or is stored and seen then."""
        return bool(did) and did == self._active

    @Property('QVariantList', notify=itemsChanged)
    def items(self):
        return self._items

    @Property('QVariantList', notify=itemsChanged)
    def homeItems(self):
        # Only ready cameras (owner, 2026-12-07: «на головний екран камера попадає тільки після того як вона вже
        # повністю прошита та готова до роботи»): one being added stays in «Пристрої» / «Додавання камери».
        return [item for item in self._items if item.get('onboardingState') == 'ready' and not item.get('archived')]

    @Property('QVariantList', notify=itemsChanged)
    def archivedItems(self):
        # Newest first (owner, 2026-12-05: the archive holds many cameras); the archiving time, then the date.
        return sorted(
            (item for item in self._items if item.get('archived')),
            key=lambda item: -int((item.get('archiveInfo') or {}).get('at') or item.get('archivedAt') or 0),
        )

    @Slot(result='QVariantList')
    def archivedList(self):
        """archivedItems for a window that goes through all of it. QML reads a list PROPERTY of Python again, whole, for
        every element taken from it: one letter in the archive's search made 200 lists of 200 cameras (0.7-1.2 s of a
        standing screen, 2026-12-24). A method's answer is read once."""
        return self.archivedItems

    @Property(int, notify=itemsChanged)
    def pendingCount(self):
        return sum(item.get('onboardingState') != 'ready' and not item.get('archived') for item in self._items)

    def _author(self):
        try:
            author = dict(self.archive_author() or {})
        except Exception:  # noqa: BLE001 - the archive works without a name
            author = {}
        return {'by': str(author.get('by') or '')[:60], 'pc': str(author.get('pc') or '')[:60]}

    def _identity(self, d, did):
        row = d.execute('SELECT identity_json FROM devices WHERE id=?', (did,)).fetchone()
        try:
            return json.loads(row[0]) if row and row[0] else {}
        except ValueError:
            return {}

    @Slot(str, result=bool)
    def archiveDevice(self, did):
        """Hide a camera from the home screen and stop using it; it can be restored or deleted later."""
        return self.archive(did)

    def archive(self, did, reason='', details=None):
        """To the archive with who, from which PC and when (owner, 2026-12-05); reason 'lost' = «Втрачено», the only one
        that may end a flight: the pilot said it here."""
        if self._in_flight(did) and reason != 'lost':
            return False
        if not any(x['id'] == did and not x.get('archived') for x in self._items):
            return False
        info = dict(self._author(), reason=reason, at=int(time.time()))
        info.update(details or {})
        with self._connect() as d:
            identity = dict(self._identity(d, did), archive=info)
            d.execute(
                "UPDATE devices SET archived_at=strftime('%s','now'),active=0,identity_json=? WHERE id=?",
                (json.dumps(identity, ensure_ascii=False), did),
            )
        self._load()
        self._tell()
        self._tell_streams()
        return True

    def mark_prepared(self, did, info):
        """«Підготовка камери» done (camera_prepare): the camera goes to the home screen, with OpenIPC's main
        video stream when no stream was confirmed yet. The same record again tells nobody: everything on the screen
        hears of a camera's change, and an open flight stood still for it every 5 minutes. When its stations were
        looked at (peers.at: only camera_prepare asks for it) is kept, and told to nobody either."""
        with self._connect() as d:
            before = self._identity(d, did)
            identity = dict(before, prepared=dict(info), onboardingState='ready')
            streams = d.execute('SELECT 1 FROM streams WHERE device_id=?', (did,)).fetchone()
            if streams and identity == before:
                return True
            d.execute('UPDATE devices SET identity_json=? WHERE id=?', (json.dumps(identity, ensure_ascii=False), did))
            item = next((x for x in self._items if x['id'] == did), None)
            if streams and item and _but_when_looked(identity) == _but_when_looked(before):
                item['openipcIdentity'] = dict(item['openipcIdentity'], prepared=dict(info))
                return True
            if not streams:
                d.execute(
                    'INSERT INTO streams(id,device_id,name,kind,port,path,protocol,enabled) VALUES(?,?,?,?,?,?,?,1)',
                    (uuid.uuid4().hex, did, 'Відео', 'main', 554, '/stream=0', 'rtsp'),
                )
        self._load()
        self._tell()
        self._tell_streams()
        return True

    def set_onboarding(self, did, state):
        """«Додавання камери»: 'found' (in «Пристрої» with «Додати»: new, or a camera that lost the station's trust),
        'adding' (being flashed / prepared by the window; still in «Пристрої», never on the home screen), 'ready'."""
        if state not in ('found', 'adding', 'ready'):
            return False
        with self._connect() as d:
            identity = self._identity(d, did)
            if not identity or identity.get('onboardingState') == state:
                return False
            identity['onboardingState'] = state
            # In flight it stays the active one: the home screen loses it after «Вийти» (_in_flight).
            d.execute(
                'UPDATE devices SET identity_json=? WHERE id=?',
                (json.dumps(identity, ensure_ascii=False), did),
            )
        self._load()
        self._tell()
        return True

    def unprepare(self, did):
        """«Підготувати ще раз» or a camera reset to its factory password: camera_prepare prepares it again; it
        stays on the home screen meanwhile."""
        with self._connect() as d:
            identity = self._identity(d, did)
            if 'prepared' not in identity:
                return False
            identity.pop('prepared')
            d.execute('UPDATE devices SET identity_json=? WHERE id=?', (json.dumps(identity, ensure_ascii=False), did))
        self._load()
        self._tell()
        return True

    def note_firmware(self, did, name):
        """The firmware the camera runs now, as the station read it on the camera itself: the record said the one of the
        last search for months («Uhiles 2.1.28» in the reports of a 2.1.45 camera, bench 2.1.45). Kept beside the
        search's own word, which decides whether the camera was reflashed (saveDiscoveredCamera)."""
        name = str(name or '').strip()
        item = next((x for x in self._items if x['id'] == did), None)
        if not name or item is None or (item.get('openipcIdentity') or {}).get('firmware') == name:
            return False
        with self._connect() as d:
            identity = self._identity(d, did)
            identity['firmwareNow'] = name
            d.execute('UPDATE devices SET identity_json=? WHERE id=?', (json.dumps(identity, ensure_ascii=False), did))
        self._load()
        self._tell()
        return True

    def note_seen_chip(self, did, chip):
        """The chip a search heard from a camera already saved: only a hint whose camera it may be (camera_home)."""
        chip = normalize_chip(chip)
        old = next((x.get('openipcIdentity') or {} for x in self._items if x['id'] == did), None)
        if not chip or old is None or old.get('chip') or old.get('seenChip') == chip:
            return
        with self._connect() as d:
            identity = dict(self._identity(d, did), seenChip=chip)
            d.execute('UPDATE devices SET identity_json=? WHERE id=?', (json.dumps(identity, ensure_ascii=False), did))
        self._load()
        self._tell()

    def note_camera_identity(self, did, mac='', macs=(), prepared=None, chip=''):
        """What the camera itself said (camera_prepare): its MAC addresses, its chip serial, and that its id is on
        it."""
        with self._connect() as d:
            if not d.execute('SELECT 1 FROM devices WHERE id=?', (did,)).fetchone():
                return False
            identity = self._identity(d, did)
            macs = [m for m in (normalize_mac(x) for x in macs or ()) if m]
            if macs:
                identity['macs'] = macs
                identity['mac'] = normalize_mac(mac) or macs[0]
            chip = normalize_chip(chip)
            if chip:
                identity['chip'] = chip
                identity.pop('seenChip', None)
            if prepared and isinstance(identity.get('prepared'), dict):
                identity['prepared'] = dict(identity['prepared'], **prepared)
            d.execute('UPDATE devices SET identity_json=? WHERE id=?', (json.dumps(identity, ensure_ascii=False), did))
        self._load()
        self._tell()
        return True

    def take_host(self, did, host, other_id):
        """The camera at ``host`` said it is ``did`` (its id on it): ``did`` takes that address and the record that
        held it (``other_id``) takes ``did``'s old one — two cameras that swapped addresses. An archived camera is
        never changed."""
        with self._connect() as d:
            rows = dict(d.execute('SELECT id,host FROM devices WHERE id IN (?,?) AND archived_at=0', (did, other_id)))
            if did not in rows:
                return False
            d.execute("UPDATE devices SET host=?,last_observed_at=strftime('%s','now') WHERE id=?", (host, did))
            if other_id in rows and other_id != did and rows[other_id] == host:
                d.execute('UPDATE devices SET host=?,last_observed_at=0 WHERE id=?', (rows[did], other_id))
        self._load()
        self._tell()
        self._tell_streams()
        return True

    def adopt_id(self, did, new_id):
        """A camera another station named first (its id on the camera, the station not in that group): this record
        takes that id, so the drone has one ID everywhere. Only for a record not prepared here yet."""
        if self._in_flight(did) or not new_id or new_id == did or any(x['id'] == new_id for x in self._items):
            return False
        with self._connect() as d:
            identity = self._identity(d, did)
            if identity.get('prepared') or not d.execute('SELECT 1 FROM devices WHERE id=?', (did,)).fetchone():
                return False
            d.execute('UPDATE devices SET id=? WHERE id=?', (new_id, did))
            d.execute('UPDATE streams SET device_id=? WHERE device_id=?', (new_id, did))
        self._load()
        self._tell()
        self._tell_streams()
        self.deviceUpdated.emit()
        return True

    def update_archive_info(self, did, **values):
        """Adds what was done after the archiving (e.g. whether the camera's access is closed)."""
        with self._connect() as d:
            identity = self._identity(d, did)
            if not identity.get('archive'):
                return False
            identity['archive'] = dict(identity['archive'], **values)
            d.execute('UPDATE devices SET identity_json=? WHERE id=?', (json.dumps(identity, ensure_ascii=False), did))
        self._load()
        self._tell()
        return True

    @Slot(str, result=bool)
    def restoreDevice(self, did):
        """Back from «Архів пристроїв»: the dialog's confirmation is enough, no automatic copy (owner, 2026-12-05)."""
        return self.restoreMany([did]) == 1

    @Slot('QVariantList', result=int)
    def restoreMany(self, ids):
        """«Повернути вибрані (N)»: one write and one reload for any number of cameras (the archive holds hundreds)."""
        archived = {x['id'] for x in self._items if x.get('archived')}
        wanted = [str(did) for did in dict.fromkeys(ids or []) if str(did) in archived]
        if not wanted:
            return 0
        back = dict(self._author(), at=int(time.time()))
        with self._connect() as d:
            for did in wanted:
                identity = self._identity(d, did)
                old = identity.pop('archive', None)
                if old:
                    history = list(identity.get('archiveHistory') or [])
                    history.append(dict(old, restoredBy=back['by'], restoredPc=back['pc'], restoredAt=back['at']))
                    identity['archiveHistory'] = history[-10:]
                d.execute(
                    'UPDATE devices SET archived_at=0,identity_json=? WHERE id=?',
                    (json.dumps(identity, ensure_ascii=False), did),
                )
        self._load()
        self._tell()
        self._tell_streams()
        return len(wanted)

    @Property('QVariantList', notify=listedStreamsChanged)
    def streams(self):
        return self._streams

    @Property('QVariantList', notify=streamsChanged)
    def activeStreams(self):
        return [x for x in self._streams if x['device_id'] == self._active and x['enabled']]

    @Property(int, notify=itemsChanged)
    def count(self):
        return len(self._items)

    @Property(str, notify=activeChanged)
    def activeId(self):
        return self._active if any(x['id'] == self._active for x in self._items) else ''

    @Property(str, notify=activeChanged)
    def activeName(self):
        return next((x['displayName'] for x in self._items if x['id'] == self._active), '')

    @Property('QVariantList', notify=discoveryChanged)
    def discovered(self):
        return self._discovered

    @Property(bool, notify=discoveryChanged)
    def scanning(self):
        return self._scanning

    @Property(str, notify=discoveryChanged)
    def discoveryStage(self):
        return self._stage

    @Property('QVariantList', constant=True)
    def interfaces(self):
        return interfaces()

    def new_device_id(self):
        """A new camera id whose short ID differs from every camera already on the station."""
        codes = {x.get('code') for x in self._items}
        while True:
            did = uuid.uuid4().hex
            if camera_code(did) not in codes:
                return did

    @Slot(str, str, str, int, str, str, result=str)
    def addDevice(self, name, typ, host, port, connection, notes):
        if not valid_host(host.strip()):
            return ''
        did = self.new_device_id()
        with self._connect() as d:
            d.execute(
                'INSERT INTO devices(id,name,type,host,port,connection,notes,active,identity_json) VALUES(?,?,?,?,?,?,?,?,?)',
                (
                    did,
                    name.strip(),
                    typ,
                    host.strip(),
                    max(1, min(int(port), 65535)),
                    connection,
                    notes.strip(),
                    0,
                    '{}',
                ),
            )
        self._load()
        self._tell()
        self.deviceAdded.emit()
        return did

    @Slot(str, result=bool)
    def deleteArchived(self, did):
        """«Архів пристроїв» → «Видалити»: the dialog's confirmation is enough, no automatic copy (owner,
        2026-12-05); only an archived camera. Forgotten completely (option «Б»): no list of deleted cameras, no
        id/MAC kept; found again by a search, it is a new camera."""
        return self.deleteManyArchived([did]) == 1

    @Slot('QVariantList', result=int)
    def deleteManyArchived(self, ids):
        """«Видалити вибрані (N)»: only archived cameras, one write and one reload; each one forgotten as above."""
        archived = {x['id'] for x in self._items if x.get('archived')}
        return self._forget([str(did) for did in dict.fromkeys(ids or []) if str(did) in archived])

    @Slot(str, result=bool)
    def forgetDevice(self, did):
        """The ⚙ of a camera that is not online → «Видалити» (owner, 2026-12-05): after the dialog's confirmation the
        camera is forgotten completely, as «Видалити» from the archive does."""
        if not any(x.get('id') == did and not x.get('archived') for x in self._items):
            return False
        return self._forget([did]) == 1

    def drop_from_group(self, did):
        """Another station removed the camera from the group (group_sync.drop): forgotten here as by «Видалити»."""
        return self._forget([did]) == 1

    def _forget(self, ids):
        """Forgets these cameras completely: one write and one reload for any number of them. Never one that is flown
        now, here or by another pilot of the group: with its record go its key on the group's hub and its passwords."""
        ids = [did for did in ids if not self.flown(did) and not self._in_flight(did)]
        if not ids:
            return 0
        with self._connect() as d:
            for did in ids:
                d.execute('DELETE FROM streams WHERE device_id=?', (did,))
                d.execute('DELETE FROM devices WHERE id=?', (did,))
        for did in ids:
            self._seen.pop(did, None)
            self._seen_stored.pop(did, None)
        self._load()
        self._tell()
        self._tell_streams()
        self.deviceRemoved.emit()
        for did in ids:
            self.deviceForgotten.emit(did)
        return len(ids)

    @Slot(str)
    def removeDevice(self, did):
        existed = any(x.get('id') == did for x in self._items)
        if not existed or self._in_flight(did) or not self._protect_change():
            return
        with self._connect() as d:
            d.execute('DELETE FROM streams WHERE device_id=?', (did,))
            d.execute('DELETE FROM devices WHERE id=?', (did,))
        self._load()
        self._tell()
        self._tell_streams()
        if existed:
            self.deviceRemoved.emit()

    @Slot(str)
    def setActive(self, did):
        if not any(
            x['id'] == did and x.get('onboardingState') == 'ready' and not x.get('archived') for x in self._items
        ):
            return
        with self._connect() as d:
            d.execute('UPDATE devices SET active=0')
            d.execute('UPDATE devices SET active=1 WHERE id=?', (did,))
        self._load()
        self._tell()
        self._tell_streams()

    @Slot()
    def clearActive(self):
        with self._connect() as d:
            d.execute('UPDATE devices SET active=0')
        self._load()
        self._tell()
        self._tell_streams()

    def fillIdentity(self, did, values):
        """Hardware facts the station read from the camera itself (chip, sensor): only fills gaps."""
        item = next((x for x in self._items if x['id'] == did), None)
        if item is None:
            return False
        identity = dict(item.get('openipcIdentity') or {})
        missing = {
            k: str(v) for k, v in (values or {}).items() if k in ('platform', 'sensor') and v and not identity.get(k)
        }
        if not missing:
            return False
        with self._connect() as d:
            row = d.execute('SELECT identity_json FROM devices WHERE id=?', (did,)).fetchone()
            try:
                stored = json.loads(row[0]) if row and row[0] else {}
            except ValueError:
                stored = {}
            stored.update(missing)
            d.execute('UPDATE devices SET identity_json=? WHERE id=?', (json.dumps(stored, ensure_ascii=False), did))
        self._load()
        self._tell()
        return True

    def _save_identity(self, did, identity):
        with self._connect() as d:
            d.execute('UPDATE devices SET identity_json=? WHERE id=?', (json.dumps(identity, ensure_ascii=False), did))

    # What the station itself wrote into a camera's record: a camera found again keeps it.
    STATION_KEYS = ('archive', 'archiveHistory', 'prepared', 'groupAddedBy', 'mac', 'macs', 'chip')
    FIRMWARE_KEYS = ('firmware', 'version', 'build', 'variant')

    def saveDiscoveredCamera(self, name, host, identity, streams, onboarding_state, existing_id=''):
        if onboarding_state not in ('ready', 'pending-firmware', 'pending-video', 'found') or not isinstance(
            identity, dict
        ):
            return ''
        did = ''
        identity = dict(identity)
        seen = normalize_mac(identity.pop('seenMac', ''))
        # What a search heard proves nothing (no licence, no recognition by it): it only says whose camera it may be.
        chip = normalize_chip(identity.pop('seenChip', ''))
        if chip:
            identity['seenChip'] = chip
        identity.pop('mac', None)
        identity.pop('macs', None)
        identity.pop('chip', None)  # only what the camera itself told preparation (note_camera_identity)
        identity['onboardingState'] = onboarding_state
        name = '' if auto_name(name, host) else str(name).strip()[:80]
        with self._connect() as d:
            row = d.execute('SELECT id FROM devices WHERE id=?', (existing_id,)).fetchone() if existing_id else None
            if row:
                did = row[0]
                old = self._identity(d, did)
                for key in self.STATION_KEYS:
                    if key in old:
                        identity[key] = old[key]
                if old.get('chip'):
                    identity.pop('seenChip', None)
                elif not chip and old.get('seenChip') and (not seen or seen in (old.get('macs') or ())):
                    identity['seenChip'] = old['seenChip']
                # The MAC a search saw counts only until the camera itself told its own (camera_prepare).
                if seen and not old.get('macs'):
                    identity['macs'] = [seen]
                # «Додавання камери» (owner, 2026-12-05): a camera the station has not added (new, deleted and found
                # again, or one that lost its trust) waits in «Пристрої» with «Додати»; only the window adds it.
                added = (old.get('onboardingState') or 'ready') in ('ready', 'adding')
                if not added:
                    onboarding_state = 'found'
                    identity['onboardingState'] = 'found'
                # Reflashed (another firmware build): prepared again (its own password, agent, guard).
                if any(str(old.get(k) or '') != str(identity.get(k) or '') for k in self.FIRMWARE_KEYS):
                    identity.pop('prepared', None)
                elif identity.get('prepared') and added:
                    # A prepared camera stays on the home screen whatever a search confirmed this time.
                    onboarding_state = 'ready'
                    identity['onboardingState'] = 'ready'
                d.execute(
                    "UPDATE devices SET name=CASE WHEN ?='' THEN name ELSE ? END,type=?,host=?,port=80,connection=?,identity_json=?,last_observed_at=strftime('%s','now') WHERE id=?",
                    (
                        name,
                        name,
                        'OpenIPC',
                        host,
                        'Network',
                        json.dumps(identity, ensure_ascii=False),
                        did,
                    ),
                )
            else:
                did = self.new_device_id()
                if seen:
                    identity['macs'] = [seen]
                onboarding_state = 'found'
                identity['onboardingState'] = 'found'
                d.execute(
                    "INSERT INTO devices(id,name,type,host,port,connection,notes,active,identity_json,last_observed_at) VALUES(?,?,?,?,?,?,?,?,?,strftime('%s','now'))",
                    (did, name, 'OpenIPC', host, 80, 'Network', '', 0, json.dumps(identity, ensure_ascii=False)),
                )
            for stream in streams if isinstance(streams, (list, tuple)) else ():
                if not isinstance(stream, dict):
                    continue
                path = str(stream.get('path') or '')
                protocol = str(stream.get('protocol') or '').lower()
                port = stream.get('port')
                if (
                    protocol != 'rtsp'
                    or not path.startswith('/')
                    or not isinstance(port, int)
                    or isinstance(port, bool)
                    or not 1 <= port <= 65535
                ):
                    continue
                exists = d.execute(
                    'SELECT 1 FROM streams WHERE device_id=? AND port=? AND path=? AND protocol=?',
                    (did, port, path, protocol),
                ).fetchone()
                if not exists:
                    d.execute(
                        'INSERT INTO streams(id,device_id,name,kind,port,path,protocol,enabled) VALUES(?,?,?,?,?,?,?,1)',
                        (uuid.uuid4().hex, did, str(stream.get('name') or 'Відео'), 'main', port, path, protocol),
                    )
        self._load()
        self._tell()
        self._tell_streams()
        if row:
            self.deviceUpdated.emit()
        else:
            self.deviceAdded.emit()
        return did

    # --- the group's shared cameras -----------------------------------------------------
    GROUP_LOCAL_KEYS = ('groupAddedBy',)

    def group_records(self):
        """This station's cameras as the group server keeps them (without local-only fields)."""
        records = []
        for item in self._items:
            identity = {k: v for k, v in item['openipcIdentity'].items() if k not in self.GROUP_LOCAL_KEYS}
            records.append(
                {
                    'id': item['id'],
                    'name': item['name'],
                    'type': item['type'],
                    'host': item['host'],
                    'port': item['port'],
                    'connection': item['connection'],
                    'identity': identity,
                    'archived': item['archived'],
                    'streams': [
                        {k: st[k] for k in ('id', 'name', 'kind', 'port', 'path', 'protocol', 'enabled')}
                        for st in self._streams
                        if st['device_id'] == item['id']
                    ],
                }
            )
        return records

    def _only_looked_at(self, did, record, identity):
        """The group's record says of this camera what is known here, only looked at later (peers.at) by another PC: it
        is kept, so that this PC does not ask the camera again, and told to nobody (as in mark_prepared)."""
        own = next((x for x in self.group_records() if x['id'] == did), None)
        if own is None or any(record.get(k) != own[k] for k in own if k != 'identity'):
            return False
        here = next(x for x in self._items if x['id'] == did)['openipcIdentity']
        return _but_when_looked(identity) == _but_when_looked(here)

    def apply_group_record(self, record):
        """Add or update a camera of the group as another pilot left it. Returns True if stored."""
        try:
            did = str(record['id'])
            name = str(record['name'])[:80]
            port = int(record.get('port') or 80)
        except (KeyError, TypeError, ValueError):
            return False
        identity = record.get('identity') if isinstance(record.get('identity'), dict) else {}
        identity = dict(identity, groupAddedBy=str(record.get('addedBy') or ''))
        archived = bool(record.get('archived'))
        if archived and self._in_flight(did):
            return False
        if self._only_looked_at(did, record, identity):
            with self._connect() as d:
                d.execute(
                    'UPDATE devices SET identity_json=? WHERE id=?', (json.dumps(identity, ensure_ascii=False), did)
                )
            next(x for x in self._items if x['id'] == did)['openipcIdentity'] = identity
            return True
        with self._connect() as d:
            row = d.execute('SELECT archived_at FROM devices WHERE id=?', (did,)).fetchone()
            values = (
                name,
                str(record.get('type') or 'OpenIPC'),
                str(record.get('host') or ''),
                port,
                str(record.get('connection') or 'Network'),
                json.dumps(identity, ensure_ascii=False),
            )
            if row:
                d.execute(
                    'UPDATE devices SET name=?,type=?,host=?,port=?,connection=?,identity_json=? WHERE id=?',
                    values + (did,),
                )
            else:
                d.execute(
                    "INSERT INTO devices(id,name,type,host,port,connection,notes,active,identity_json,last_observed_at) VALUES(?,?,?,?,?,?,'',0,?,0)",
                    (did,) + values,
                )
            if archived and not (row and row[0]):
                d.execute("UPDATE devices SET archived_at=strftime('%s','now'),active=0 WHERE id=?", (did,))
            elif not archived:
                d.execute('UPDATE devices SET archived_at=0 WHERE id=?', (did,))
            streams = record.get('streams') if isinstance(record.get('streams'), list) else None
            if streams is not None:
                d.execute('DELETE FROM streams WHERE device_id=?', (did,))
                for st in streams:
                    try:
                        sport = int(st['port'])
                        path, protocol = str(st['path']), str(st['protocol']).lower()
                    except (KeyError, TypeError, ValueError):
                        continue
                    if protocol not in ('rtsp', 'udp', 'rtp') or not 1 <= sport <= 65535:
                        continue
                    d.execute(
                        'INSERT OR REPLACE INTO streams(id,device_id,name,kind,port,path,protocol,enabled) VALUES(?,?,?,?,?,?,?,?)',
                        (
                            str(st.get('id') or uuid.uuid4().hex),
                            did,
                            str(st.get('name') or 'Відео')[:60],
                            str(st.get('kind') or 'main')[:20],
                            sport,
                            path[:200],
                            protocol,
                            1 if st.get('enabled', True) else 0,
                        ),
                    )
        self._load()
        self._tell()
        self._tell_streams()
        return True

    @Slot(str, result=bool)
    def markObserved(self, host):
        address = str(host or '').strip()
        if not address:
            return False
        with self._connect() as d:
            changed = d.execute(
                "UPDATE devices SET last_observed_at=strftime('%s','now'),last_seen_address=host WHERE host=?",
                (address,),
            ).rowcount
        if changed:
            self._load()
            self._tell()
        return changed > 0

    def noteSeen(self, did, address='', now=None):
        """A connection of the camera answers (connections_runtime): when and at which address it was seen last, for
        the ⚙ of a camera that is not online (owner, 2026-12-05). In memory at once, on disk at most once a minute
        (or when the address changes); nothing is announced and the camera's record is not touched (a changed record
        would rebuild the home cards at every probe): the probe's own change refreshes the screen. The disk write
        runs in its own thread: the probes answer on the screen's thread."""
        now = int(time.time() if now is None else now)
        item = next((x for x in self._items if x.get('id') == did), None)
        if item is None:
            return False
        address = str(address or '').strip() or self._seen.get(did, (0, ''))[1] or item.get('lastSeenAddress') or ''
        self._seen[did] = (now, address)
        stored = self._seen_stored.get(did, (0, None))
        if now - stored[0] < SEEN_WRITE_S and stored[1] == address:
            return True
        self._seen_stored[did] = (now, address)

        def write():
            with self._connect() as d:
                d.execute('UPDATE devices SET last_observed_at=?,last_seen_address=? WHERE id=?', (now, address, did))

        self._seen_writer.put(write)
        return True

    def flushSeen(self):
        self._seen_writer.flush()

    def last_seen_address(self, did) -> str:
        """Where the camera answered last (this run, else the stored one): the camera's logs after a flight."""
        address = self._seen.get(did, (0, ''))[1]
        if address:
            return address
        item = next((x for x in self._items if x.get('id') == did), {})
        return str(item.get('lastSeenAddress') or '')

    def seenAll(self) -> dict:
        """{camera id: when it answered last} for every camera, in one pass (seenAt walks the list for each one)."""
        return {
            x.get('id', ''): max(int(x.get('lastObservedAt') or 0), self._seen.get(x.get('id'), (0, ''))[0])
            for x in self._items
        }

    @Slot(str, result=float)
    def seenAt(self, did):
        """When the camera answered last (time.time(), this run or stored); 0 = never."""
        item = next((x for x in self._items if x.get('id') == did), {})
        return max(int(item.get('lastObservedAt') or 0), self._seen.get(did, (0, ''))[0])

    @Slot(str, result=str)
    def lastSeenText(self, did):
        item = next((x for x in self._items if x.get('id') == did), {})
        at, address = self._seen.get(did, (0, ''))
        if int(item.get('lastObservedAt') or 0) > at:  # a search saw it later
            at, address = item.get('lastObservedAt'), item.get('lastSeenAddress')
        return seen_text(at, address)

    @Slot(str, str, str, int, str, str, result=str)
    def addStream(self, did, name, kind, port, path, protocol):
        if not any(x['id'] == did for x in self._items):
            return ''
        sid = uuid.uuid4().hex
        with self._connect() as d:
            d.execute(
                'INSERT INTO streams(id,device_id,name,kind,port,path,protocol,enabled) VALUES(?,?,?,?,?,?,?,1)',
                (
                    sid,
                    did,
                    name.strip() or 'Відео',
                    kind.strip() or 'main',
                    max(1, min(int(port), 65535)),
                    path.strip() or '/',
                    protocol.strip().lower() or 'rtsp',
                ),
            )
        self._load()
        self._tell_streams()
        return sid

    @Slot(str)
    def removeStream(self, sid):
        if not any(x.get('id') == sid for x in self._streams) or not self._protect_change():
            return
        with self._connect() as d:
            d.execute('DELETE FROM streams WHERE id=?', (sid,))
        self._load()
        self._tell_streams()

    @Slot(result='QVariantMap')
    def exportSnapshot(self):
        devices = [
            {k: x[k] for k in ('id', 'name', 'type', 'host', 'port', 'connection', 'notes')} for x in self._items
        ]
        identities = [
            {'device_id': x['id'], **dict(x.get('openipcIdentity') or {})}
            for x in self._items
            if (x.get('openipcIdentity') or {}).get('verified')
        ]
        return {
            'devices': devices,
            'streams': [dict(x) for x in self._streams],
            'videoProfiles': [],
            'openipcIdentities': identities,
            'activeDeviceId': self._active,
            'archivedDeviceIds': [x['id'] for x in self._items if x.get('archived')],
        }

    @Slot('QVariantMap', result=bool)
    def validateSnapshot(self, value):
        required = {'devices', 'streams', 'videoProfiles', 'openipcIdentities', 'activeDeviceId'}
        # 'archivedDeviceIds' is optional so backups made before the archive still restore.
        if not isinstance(value, dict) or not required <= set(value) <= required | {'archivedDeviceIds'}:
            return False
        if not all(
            isinstance(value[k], list) for k in ('devices', 'streams', 'videoProfiles', 'openipcIdentities')
        ) or not isinstance(value['activeDeviceId'], str):
            return False
        ids = []
        for d in value['devices']:
            if (
                not isinstance(d, dict)
                or set(d) != {'id', 'name', 'type', 'host', 'port', 'connection', 'notes'}
                or not d.get('id')
                or not isinstance(d.get('name'), str)
                or not valid_host(str(d.get('host', '')))
            ):
                return False
            ids.append(d['id'])
        if len(ids) != len(set(ids)) or (value['activeDeviceId'] and value['activeDeviceId'] not in ids):
            return False
        archived = value.get('archivedDeviceIds', [])
        if not isinstance(archived, list) or any(not isinstance(i, str) or i not in ids for i in archived):
            return False
        stream_ids = []
        for s in value['streams']:
            if not isinstance(s, dict) or s.get('device_id') not in ids or not s.get('id'):
                return False
            stream_ids.append(s['id'])
        if len(stream_ids) != len(set(stream_ids)):
            return False
        return not any(
            not isinstance(i, dict) or i.get('device_id') not in ids or i.get('verified') is not True
            for i in value['openipcIdentities']
        )

    @Slot('QVariantMap', result=bool)
    def restoreSnapshot(self, value):
        return self._write_snapshot(value, keep_local=False)

    def mergeSnapshot(self, value) -> bool:
        """restoreSnapshot for changes of another PC (cloud_station): what this PC alone knows about a camera it
        keeps (where it was last seen, when it was archived, an identity not verified yet)."""
        return self._write_snapshot(value, keep_local=True)

    def _write_snapshot(self, value, keep_local):
        if not self.validateSnapshot(value):
            return False
        flown = self._active
        if flown and (
            flown not in [x['id'] for x in value['devices']] or flown in (value.get('archivedDeviceIds') or [])
        ):
            return False  # after the flight (_in_flight)
        if not self._protect_change():
            return False
        try:
            with self._connect() as d:
                d.execute('BEGIN IMMEDIATE')
                old = {}
                if keep_local:
                    rows = d.execute(
                        'SELECT id,identity_json,last_observed_at,archived_at,last_seen_address FROM devices'
                    )
                    old = {r[0]: r[1:] for r in rows}
                d.execute('DELETE FROM streams')
                d.execute('DELETE FROM devices')
                for item in value['devices']:
                    active = int(item['id'] == (flown or value['activeDeviceId']))
                    identity = next((x for x in value['openipcIdentities'] if x.get('device_id') == item['id']), {})
                    archived_at = int(time.time()) if item['id'] in value.get('archivedDeviceIds', []) else 0
                    d.execute(
                        'INSERT INTO devices(id,name,type,host,port,connection,notes,active,identity_json,archived_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
                        (
                            item['id'],
                            item['name'],
                            item['type'],
                            item['host'],
                            int(item['port']),
                            item['connection'],
                            item['notes'],
                            0 if archived_at else active,
                            json.dumps({k: v for k, v in identity.items() if k != 'device_id'}, ensure_ascii=False),
                            archived_at,
                        ),
                    )
                    if item['id'] in old:
                        kept_identity, seen_at, was_archived, address = old[item['id']]
                        d.execute(
                            'UPDATE devices SET last_observed_at=?,last_seen_address=? WHERE id=?',
                            (seen_at, address, item['id']),
                        )
                        if archived_at and was_archived:
                            d.execute('UPDATE devices SET archived_at=? WHERE id=?', (was_archived, item['id']))
                        if not identity:
                            d.execute('UPDATE devices SET identity_json=? WHERE id=?', (kept_identity, item['id']))
                for s in value['streams']:
                    d.execute(
                        'INSERT INTO streams(id,device_id,name,kind,port,path,protocol,enabled) VALUES(?,?,?,?,?,?,?,?)',
                        (
                            s['id'],
                            s['device_id'],
                            s['name'],
                            s['kind'],
                            int(s['port']),
                            s['path'],
                            s['protocol'],
                            int(bool(s.get('enabled'))),
                        ),
                    )
        except (sqlite3.Error, KeyError, TypeError, ValueError):
            return False
        self._load()
        self._tell()
        self._tell_streams()
        self.deviceListRestored.emit()
        return True

    def snapshot(self):
        return {'devices': self._items, 'streams': self._streams}
