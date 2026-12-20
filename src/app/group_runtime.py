"""The group of the active account, for QML: create a server, join or sign in, keep cameras and
settings the same on every station of the group, lock a camera in flight.

Owner: the station is the group's server (group_server) and its WireGuard hub (wireguard_hub). Member: the station
is a client of that hub and talks to the server at 10.47.0.1 (owner, 2026-12-08: ZeroTier removed). Setting up a
new account happens before the station switches to it, so the password typed in the wizard is used at once and
never stored.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import app_paths
import gui_offload
from group_client import WireGuardJoin, http_json
from group_server import MIN_PASSWORD, PORT, WIREGUARD, GroupServerState, start_http, wg_node
from group_sync import GroupSync
from qml_safe import plain
from settings_sync import GROUP, PERSONAL, FileSet

WG_TIMEOUT_S = 45  # the hub applies a key through its SYSTEM task (up to ~30 s)
WG_PING_EVERY_MS = 15000  # a WireGuard group: is the hub (the group server) answering?
WG_SWITCH_AFTER = 3  # failed checks before the station tries the hub's next address
STATE_TEXT = {
    '': '',
    'creating': 'Створюю сервер групи…',
    'ready': 'Сервер групи працює',
    'joining': 'Підключаюся до сервера групи…',
    'waiting': 'Чекаємо, поки власник сервера погодить',
    'approved': 'Ви в групі',
    'declined': 'Власник сервера відхилив запит',
    'failed': 'Не вдалося',
}
ERRORS = {
    'password': 'Неправильний пароль для цієї пошти.',
    'password-short': 'Пароль має бути щонайменше з 8 символів.',
}


def round_trip_ms(address, port, timeout=2.0):
    """How long a connection to the group server takes, in ms; None when it does not answer."""
    import socket
    import time as _time

    start = _time.perf_counter()  # monotonic steps 15.6 ms on Windows (Python 3.11)
    try:
        with socket.create_connection((address, port), timeout=timeout):
            return max(1, round((_time.perf_counter() - start) * 1000))
    except OSError:
        return None


def reachable(address, port, timeout=2.0):
    import socket

    try:
        with socket.create_connection((address, port), timeout=timeout):
            return True
    except OSError:
        return False


class GroupRuntime(QObject):
    changed = Signal()
    restartRequested = Signal()
    _report = Signal(str, str, str, str)
    _created = Signal(str, str)
    _joined = Signal(str, object)
    _synced = Signal(object)
    _probed = Signal(object)
    _pinged = Signal(int)
    _left = Signal(str)  # 'current' / 'all': the hub's work for leaving is done

    def __init__(
        self,
        account,
        state_path=None,
        serve=True,
        run_async=True,
        interval_ms=3000,
        vault=None,
        probe=None,
        parent=None,
    ):
        super().__init__(parent)
        self._vault = vault
        self.flash_marks = None  # flash_mark.FlashRegistry, set by main
        self._account = account
        self._serve = serve
        self._run_async = run_async
        self._server = None
        self._join = None
        self._state_path = state_path
        self._state = GroupServerState(self._path_for(account.activeId), vault=vault)
        self._state_id = account.activeId  # the server self._state belongs to
        self._status = ''
        self._message = ''
        self._devices = None
        self._connections = None
        self._sync = None
        self._files = []
        self._flights = {}
        self._flying = ''
        self._sync_busy = False
        self._name_sent = None  # the station name the group last took (None: not sent in this run)
        self._my_node = ''
        self._restart_pending = False
        self._probe = probe or reachable
        self._ping = round_trip_ms
        self._ping_ms = -1
        self._pinging = False
        self._pinged.connect(self._on_pinged)
        self._server_states = {}
        self._probing = False
        self._probed.connect(self._on_probed)
        self._leaving = False
        self._left.connect(self._on_left)
        self.wireguard_hub = None  # wireguard_hub.WireGuardHub, set by main: the group's network
        self._wg_fails = 0
        self._wg_timer = QTimer(self)
        self._wg_timer.setInterval(WG_PING_EVERY_MS)
        self._wg_timer.timeout.connect(self._wg_check)
        # One-shot timers are the runtime's own children (never QTimer.singleShot with a callable): they die with it, so
        # nothing is left queued for an object that is gone (a crash at the next event loop on Linux, 2026-12-07).
        self._wg_soon = self._one_shot(0, self._update_wg_timer)
        self._wg_first = self._one_shot(2000, self._wg_check)
        self._report.connect(self._on_report)
        self._created.connect(self._on_created)
        self._joined.connect(self._on_joined)
        self._synced.connect(self._on_synced)
        self._sync_worker = gui_offload.Worker('group-sync')
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._tick)
        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(5000)
        self._sync_timer.timeout.connect(self.syncNow)
        account.changed.connect(self._account_changed)
        if hasattr(account, 'keyChanged'):
            account.keyChanged.connect(self._key_changed)

    # --- the servers list: is each server there? ------------------------------------------
    @Property('QVariantMap', notify=changed)
    def serverStates(self):
        """Per account: 'here' (this station is the server), 'stopped' (own server, while the station
        works on another one), 'online' / 'offline' (a joined server answers or not), 'checking'."""
        return dict(self._server_states)

    # --- the flight bar: the delay to the group server ----------------------------------------
    @Property(int, notify=changed)
    def serverPingMs(self):
        """-1 unknown or not in a group, 0 this station is the server, else ms to the server."""
        return self._ping_ms

    @Slot()
    def measurePing(self):
        if self._pinging:
            return
        if not self._in_group():
            self._set_ping(-1)
            return
        if self._account.mode == 'owner':
            self._set_ping(0)
            return
        address = self._server_address()
        if not address:
            self._set_ping(-1)
            return
        self._pinging = True

        def work():
            ms = self._ping(address, PORT)
            self._pinged.emit(-2 if ms is None else int(ms))

        self._work(work)

    def _on_pinged(self, ms):
        self._pinging = False
        self._set_ping(ms)
        if self._wireguard_member():
            self._wg_fails = 0 if ms >= 0 else self._wg_fails + 1
            hub = self.wireguard_hub
            if self._wg_fails >= WG_SWITCH_AFTER and hub is not None:
                # The hub does not answer at this address: the next one of the group's (public IPv4, IPv6, LAN).
                self._wg_fails = 0
                self._next_wg_endpoint()
                hub.checkReach()

    def _wg_check(self):
        if self._wireguard_member():
            self.measurePing()
        elif self._account.mode == 'owner' and self._in_group_any():
            self.changed.emit()  # the hub's own state (wireguardHub) is read live

    def _set_ping(self, ms):
        if ms != self._ping_ms:
            self._ping_ms = ms
            self.changed.emit()

    @Slot()
    def probeServers(self):
        if self._probing:
            return
        states, targets = {}, []
        for a in self._account.servers:
            entry = self._account.entry(a['id'])
            server = entry.get('server') or {}
            if a['mode'] == 'owner':
                states[a['id']] = 'here' if a['active'] else 'stopped'
            elif a['mode'] == 'member' and server.get('status') == 'approved':
                if not a['active']:
                    continue  # this PC's tunnel points at the active group's hub only
                import wireguard_hub

                states[a['id']] = self._server_states.get(a['id']) or 'checking'
                targets.append((a['id'], wireguard_hub.HUB_IP))
        self._server_states = states
        self.changed.emit()
        if not targets:
            return
        self._probing = True

        def work():
            self._probed.emit({account_id: self._probe(address, PORT) for account_id, address in targets})

        self._work(work)

    def _on_probed(self, result):
        self._probing = False
        for account_id, ok in result.items():
            if account_id in self._server_states:
                self._server_states[account_id] = 'online' if ok else 'offline'
        self.changed.emit()

    # --- leaving a server ----------------------------------------------------------------
    # Code audit 2.1.26 (C1): the hub's SYSTEM task waits up to ~60 s (schtasks + its answer), it ran on the screen's
    # thread and the station stood. Now the hub's work runs in a worker; the account changes (and the station restarts)
    # on the screen's thread only after it is done, so a restart never cuts the hub's change in half.
    @Property(bool, notify=changed)
    def leaving(self):
        """Leaving a server: the hub's work is under way (the station restarts when it is done)."""
        return self._leaving

    def _on_a_server(self):
        return any(s.get('id') == self._account.activeId for s in self._account.servers)

    def _leave_in_worker(self, what, work):
        self._leaving = True
        self.changed.emit()

        def job():
            try:
                work()
            except Exception:  # noqa: BLE001 - the account still changes: the group is left on this PC
                pass
            finally:
                self._left.emit(what)

        self._work(job)

    def _on_left(self, what):
        self._leaving = False
        ok = self._account.leaveCurrent() if what == 'current' else self._account.leave_all()
        if not ok:
            self._message = 'Не вдалося вийти з групи. Спробуйте ще раз.'
        self.changed.emit()

    @Slot(result=bool)
    def leaveServer(self):
        """Leave the current server (a member: this PC leaves the hub's tunnel) or delete the own group (the owner:
        its lobby and member stations come off the hub), then restart on another account. True: started."""
        if self._flying or self._account.inFlight or self._leaving or not self._on_a_server():
            return False
        hub = self.wireguard_hub if self._account.mode == 'member' else None
        state = self._state if self._account.mode == 'owner' else None
        server, self._server = self._server, None

        def work():
            if hub is not None:
                hub.leave_group_tunnel()
            if server is not None:
                server.shutdown()
            if state is not None:
                state.delete_group()

        self._leave_in_worker('current', work)
        return True

    @Slot(str, result=bool)
    def removeServer(self, server_id):
        """Delete a saved server from the list without moving to it (owner, 2026-12-06, «А»): an own group is deleted
        (its member stations off the hub; the hub's lobby belongs to the active group and stays), another's is left."""
        if self._flying or self._account.inFlight or not server_id or server_id == self._account.activeId:
            return False
        s = next((x for x in self._account.all_servers() if x.get('id') == server_id), None)
        if s is None:
            return False
        if s.get('mode') == 'owner':
            path, vault = self._path_for(server_id), self._vault
            self._work(lambda: GroupServerState(path, vault=vault).delete_group(lobby=False))
        return self._account.remove_other(server_id)

    @Slot(result=bool)
    def leaveAllServers(self):
        """Leave every server of the account (the account stays); an own server stops and its group goes away."""
        if self._flying or self._account.inFlight or self._leaving or not self._account.servers:
            return False
        server, self._server = self._server, None
        hub = self.wireguard_hub
        leave_tunnel = hub is not None and any(s['mode'] == 'member' for s in self._account.servers)
        owned = [
            (
                self._state if s['id'] == self._account.activeId else None,
                self._path_for(s['id']),
                s['id'] == self._account.activeId,
            )
            for s in self._account.servers
            if s['mode'] == 'owner'
        ]
        vault = self._vault

        def work():
            if server is not None:
                server.shutdown()
            if leave_tunnel:
                hub.leave_group_tunnel()
            for state, path, active in owned:
                try:
                    (state or GroupServerState(path, vault=vault)).delete_group(lobby=active)
                except Exception:  # noqa: BLE001 - the next group is still deleted
                    pass

        self._leave_in_worker('all', work)
        return True

    def _path_for(self, account_id):
        if self._state_path is not None and account_id == self._account.activeId:
            return self._state_path
        return app_paths.account_data(account_id) / 'group-server.json'

    def _one_shot(self, ms, slot):
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(ms)
        timer.timeout.connect(slot)
        return timer

    def _work(self, fn):
        if self._run_async:
            threading.Thread(target=fn, daemon=True).start()
        else:
            fn()

    # --- start ------------------------------------------------------------------------
    @Slot()
    def start(self):
        self._account_changed()

    def _account_changed(self):
        mode = self._account.mode
        self._wg_soon.start()
        if self._sync is not None and not self._sync_timer.isActive():
            self._sync_timer.start()
        if mode == 'owner':
            if self._state.ready:
                # «Назва цієї станції» changed here: the group's list of stations shows it at once.
                if self._state.set_station_name(self._state.node_id, self._account.stationName)[0] == 200:
                    self._name_sent = self._account.stationName
                if self._status not in ('ready',):
                    self._status, self._message = 'ready', STATE_TEXT['ready']
                self._start_server()
            elif self._status not in ('creating', 'failed'):
                self._status, self._message = (
                    'failed',
                    'Сервер групи ще не створено. Введіть пароль і спробуйте ще раз.',
                )
        elif mode == 'member':
            server = self._account.server_info()
            if server.get('status') == 'approved':
                if self._status != 'approved':
                    self._status, self._message = 'approved', 'Ви в групі «' + server.get('name', '') + '»'
                if self._account.stationName != self._name_sent:  # a new station name goes to the group at once
                    QTimer.singleShot(0, self.syncNow)
            elif self._join is None and server.get('requestId') and server.get('status') == 'pending':
                self._start_join(self._account.activeId, server, '')
            elif (
                self._join is None
                and server.get('code')
                and self._account.server_key()
                and self._status not in ('waiting', 'joining', 'failed', 'declined')
            ):
                # A server that came back with a copy: the station joins it by itself, once.
                self._start_join(self._account.activeId, server, self._account.server_key())
            elif self._join is None and self._status not in ('waiting', 'joining', 'failed', 'declined'):
                self._status, self._message = 'failed', 'Запит ще не надіслано. Введіть пароль і спробуйте ще раз.'
        self.changed.emit()

    # --- setting up an account's group (wizard) ------------------------------------------------
    @Slot(str, str)
    def setUp(self, account_id, password):
        """Create the server (owner) or join / sign in (member) for a just-created account."""
        entry = self._account.entry(account_id)
        if not entry:
            return
        # No password of its own: the group servers know the pilot by the account's key.
        password = password or self._account.server_key()
        if entry.get('mode') == 'owner':
            if len(password) < MIN_PASSWORD:
                self._status, self._message = 'failed', ERRORS['password-short']
                self.changed.emit()
                return
            self._create(account_id, entry, password)
        elif entry.get('mode') == 'member':
            self._start_join(account_id, entry.get('server') or {}, password)

    def _create(self, account_id, entry, password):
        self._status, self._message = 'creating', STATE_TEXT['creating']
        state = (
            self._state
            if account_id == self._account.activeId
            else GroupServerState(self._path_for(account_id), vault=self._vault)
        )
        owner = {
            'callsign': entry.get('callsign', ''),
            'email': entry.get('email', ''),
            'stationName': self._account.stationName,
        }
        name = (entry.get('server') or {}).get('name', '')
        hub = self.wireguard_hub

        self._made = state

        def work():
            # The hub on this PC first (Windows asks once, «Так»).
            if hub is None or not hub.ensure_ready():
                self._created.emit(
                    account_id,
                    'WireGuard на цьому ПК не налаштовано. Натисніть «Спробувати ще» і погодьтеся («Так») у вікні Windows.',
                )
                return
            self._created.emit(account_id, state.create(name, owner, password))

        self.changed.emit()
        self._work(work)

    def _on_created(self, account_id, error):
        if error:
            self._status, self._message = 'failed', error
            reports = getattr(self, 'reports', None)  # «Звіти»: the real reason (owner, «Тести 2.0.49»)
            if reports is not None:
                reports.write('group-create', error, {'detail': getattr(self._made, 'last_problem', '')}, problem=True)
        else:
            self._status, self._message = 'ready', STATE_TEXT['ready']
            if account_id == self._account.activeId:
                # The same state object: its secrets are in memory even where no vault keeps them.
                self._state = self._made
                self._state_id = account_id
                self._start_server()
        self.changed.emit()

    @Slot(str, result=str)
    def makeGroup(self, name):
        """Turn the local server into this account's group server, keeping its cameras and presets."""
        if self._flying:
            return 'Під час польоту недоступно.'
        error = self._account.makeGroup(name)
        if not error:
            self._account.update_server(network=WIREGUARD)
            self.setUp(self._account.activeId, '')
        return error

    @Slot(str)
    def retryCreate(self, password):
        if self._account.mode == 'owner' and not self._state.ready:
            self.setUp(self._account.activeId, password)

    def _start_server(self):
        self._update_wg_timer()
        if self._serve and self._server is None:
            try:
                self._server = start_http(self._state)
            except OSError:
                self._message = 'Не вдалося відкрити сервер групи на цьому комп’ютері.'
        self._timer.start()

    def _tick(self):
        if self._account.mode == 'owner' and self._state.ready:
            seen = (tuple(r['requestId'] for r in self._state.pending()), len(self._state.members()))
            if seen != getattr(self, '_seen', None):
                self._seen = seen
                self.changed.emit()

    # --- joining / signing in --------------------------------------------------------------------
    def _start_join(self, account_id, server, password):
        if not server.get('code'):
            return
        # At once, not at the worker's first report: the wizard's «Далі» waits while this runs («Тести 2.0.50»).
        self._status, self._message = 'joining', STATE_TEXT['joining']
        self.changed.emit()
        self._join = WireGuardJoin(self.wireguard_hub)
        entry = self._account.entry(account_id)
        profile = {
            'callsign': entry.get('callsign', ''),
            'email': entry.get('email', ''),
            'stationName': self._account.stationName,
            'password': password,
        }

        def report(state, message, request_id=''):
            self._report.emit(account_id, state, message, request_id)

        def work():
            self._joined.emit(account_id, self._join.run(server['code'], profile, report, server.get('requestId', '')))

        self._work(work)

    def _on_report(self, account_id, state, message, request_id):
        self._status, self._message = state, message
        if request_id:
            self._account.update_server_for(account_id, requestId=request_id, status='pending')
        self.changed.emit()

    def _on_joined(self, account_id, result):
        self._join = None
        if result.get('status') == 'approved':
            self._account.update_server_for(
                account_id,
                status='approved',
                network=WIREGUARD,
                wg=result['wg'],
                serverNode=result.get('serverNode', ''),
                name=result.get('serverName', ''),
                owner=result.get('serverOwner', ''),
            )
            self._update_wg_timer()
        elif result.get('status') == 'declined':
            self._account.update_server_for(account_id, status='declined')
        elif result.get('error') in ERRORS:
            self._status, self._message = 'failed', ERRORS[result['error']]
        self.changed.emit()

    @Slot(str)
    def retryJoin(self, password):
        if self._account.mode == 'member' and self._join is None:
            server = self._account.server_info()
            if server.get('status') != 'approved':
                self._account.update_server(status='pending', requestId='')
                self._start_join(
                    self._account.activeId, self._account.server_info(), password or self._account.server_key()
                )

    def _key_changed(self, old, new):
        # The account's password changed: the current group server learns the new key.
        if old and new and old != new and self._in_group():
            # Code audit 2.1.26 (C2): the server's HTTP (5 s a step) and the password's hashing run in a worker.
            mode, url = (
                self._account.mode,
                (self._server_url('/v1/me/password') if self._account.mode != 'owner' else ''),
            )
            state = self._state
            self._work(lambda: self._change_password(mode, state, url, old, new))

    # --- the group's cameras and settings --------------------------------------------------------
    def attach(self, devices, connections, data_folder=None):
        self._devices = devices
        self._connections = connections
        self._sync = GroupSync(
            devices,
            connections.links_for,
            connections.apply_links,
            # The camera in flight is never changed or archived by another pilot's record until the landing.
            hold=lambda did: bool(self._account.inFlight and did == devices.activeId),
        )
        folder = data_folder or app_paths.ACCOUNT_DATA
        personal = data_folder or app_paths.PERSONAL_DATA
        state = folder / 'settings-sync.json'
        self._files = [
            ('me', FileSet(personal, PERSONAL, state, 'me')),
            ('group', FileSet(folder, GROUP, state, 'group')),
        ]
        if not self._sync_timer.isActive():
            self._sync_timer.start()

    def _in_group(self):
        if self._sync is None:
            return False
        if self._account.mode == 'owner':
            return self._state.ready
        return self._account.mode == 'member' and self._account.server_info().get('status') == 'approved'

    def network_kind(self):
        """'wireguard' in a group (the only network of a group since 2026-12-08), '' outside one."""
        return WIREGUARD if self._account.mode in ('owner', 'member') else ''

    def _wireguard_member(self):
        return self._account.mode == 'member'

    def _main_network(self):
        """The group's id: «wg-<server node>» ('' outside a group)."""
        if self._account.mode == 'owner' and self._state.ready:
            return 'wg-' + self._state.node_id
        if self._wireguard_member():
            info = self._account.server_info()
            return 'wg-' + str(info.get('serverNode') or '') if info.get('status') == 'approved' else ''
        return ''

    def _server_address(self):
        import wireguard_hub

        return wireguard_hub.HUB_IP if self._wireguard_member() else ''

    def _server_url(self, path):
        import wireguard_hub

        return f'http://{wireguard_hub.HUB_IP}:{PORT}{path}'

    def _update_wg_timer(self):
        wanted = self._in_group_any()
        if wanted and not self._wg_timer.isActive():
            self._wg_timer.start()
            self._wg_first.start()
        elif not wanted and self._wg_timer.isActive():
            self._wg_timer.stop()

    def _in_group_any(self):
        if self._account.mode == 'owner':
            return self._state.ready
        return self._account.mode == 'member' and self._account.server_info().get('status') == 'approved'

    def _next_wg_endpoint(self):
        info = self._account.server_info()
        wg = dict(info.get('wg') or {})
        points = list(wg.get('endpoints') or [])
        if len(points) < 2:
            return
        current = wg.get('endpoint') if wg.get('endpoint') in points else points[0]
        wg['endpoint'] = points[(points.index(current) + 1) % len(points)]
        self._account.update_server(wg=wg)

    @Slot()
    def syncNow(self):
        if not self._in_group() or self._sync_busy:
            return
        active = getattr(self._devices, 'activeId', '') or ''
        release = self._flying if self._flying and self._flying != active else ''
        self._flying = active
        changes = self._sync.changes()
        # Disk and key store reads (flash key, settings files, SSH key) happen in the sync thread, not here:
        # on the screen's thread they froze the start for 2.7 s (bench run 2.1.38).
        if self._account.mode == 'owner':
            self._sync_busy = True
            self._sync_run(lambda: self._synced.emit(self._owner_sync(changes, release, active)))
            return
        self._sync_busy = True
        hub = self.wireguard_hub
        name = self._account.stationName

        def work():
            try:
                flash_out, outgoing = self._gather_outgoing()
                own_key = self._own_ssh_key()
            except (OSError, ValueError, KeyError):
                flash_out, outgoing, own_key = None, [], ''
            result = {
                'sent': [],
                'cameras': None,
                'me': self._my_node,
                'refused': '',
                'settingsSent': [],
                'settings': {},
                'settingsPending': [scope for scope, blob in outgoing if blob],
            }
            try:
                if not result['me'] and hub is not None:
                    result['me'] = wg_node(hub.own_key())  # the server knows this station by its WireGuard key
                if name != self._name_sent:
                    code, _ = http_json('POST', self._server_url('/v1/me/station'), {'stationName': name})
                    if code == 200:
                        result['nameSent'] = name
                for record in changes:
                    code, body = http_json('POST', self._server_url('/v1/cameras'), {'camera': record})
                    if code == 200:
                        result['sent'].append(body.get('camera') or record)
                if flash_out is not None:
                    code, body = http_json('POST', self._server_url('/v1/flash'), flash_out)
                    if code == 200 and isinstance(body, dict):
                        result['flash'] = (flash_out['marks'], body)
                for scope, blob in outgoing:
                    if blob and http_json('POST', self._server_url(f'/v1/{scope}/settings'), blob)[0] == 200:
                        result['settingsSent'].append((scope, blob))
                for scope, _ in self._files:
                    code, body = http_json('GET', self._server_url(f'/v1/{scope}/settings'))
                    if code == 200:
                        result['settings'][scope] = body
                # The group's one camera password (owner, 2026-12-06: «Б»): every station logs into every camera.
                code, body = http_json('GET', self._server_url('/v1/camera-password'))
                if code == 200 and isinstance(body, dict):
                    result['cameraPassword'] = body.get('gens')
                # Who may log in to the group's cameras (audit №5): this station's key in, the members' keys back.
                code, body = http_json('POST', self._server_url('/v1/ssh-keys'), {'key': own_key or ''})
                if code == 200 and isinstance(body, dict):
                    result['sshKeys'] = body.get('keys')
                if release:
                    http_json('POST', self._server_url('/v1/flight'), {'cameraId': release, 'active': False})
                if active:
                    code, body = http_json('POST', self._server_url('/v1/flight'), {'cameraId': active, 'active': True})
                    result['refused'] = body.get('flyingBy', '') if code == 409 else ''
                code, body = http_json('GET', self._server_url('/v1/cameras'))
                if code == 200:
                    result['cameras'] = body.get('cameras') or []
                    result['server'] = {
                        'name': str(body.get('serverName') or '')[:40],
                        'owner': str(body.get('serverOwner') or '')[:40],
                    }
            except (OSError, ValueError, KeyError):
                pass
            self._synced.emit(result)

        self._sync_run(work)

    def _gather_outgoing(self):
        """What this station sends at a sync: its flash key and new marks, and the settings files that changed.
        Reads the disk and the key store: only in the sync thread."""
        # The station's public flash key and its new marks (flash_mark): the group trusts cameras its stations flashed.
        marks = getattr(self, 'flash_marks', None)
        flash_out = marks.outgoing() if marks is not None else None
        # The group's settings are the owner's: a member's station only receives them.
        outgoing = [
            (scope, fs.outgoing() if scope != 'group' or self._account.mode == 'owner' else None)
            for scope, fs in self._files
        ]
        return flash_out, outgoing

    def _sync_run(self, fn):
        """Every 5 s: in ONE long-lived thread (gui_offload.Worker), never on the screen's thread. The group PC's own
        sync saved the group's state (JSON + sealed keys from Credential Manager) on the screen every 5 s (audit after
        the bench run 2026-12-10)."""
        if self._run_async:
            self._sync_worker.submit(fn)
        else:
            fn()

    def _owner_sync(self, changes, release, active):
        """The group PC talks to its own group server's state directly (no HTTP); in the sync thread."""
        try:
            flash_out, outgoing = self._gather_outgoing()
            return self._owner_sync_steps(changes, flash_out, outgoing, release, active)
        except (OSError, ValueError, KeyError):
            return {
                'sent': [],
                'cameras': None,
                'me': self._my_node,
                'refused': '',
                'settingsSent': [],
                'settings': {},
                'settingsPending': [],
            }

    def _owner_sync_steps(self, changes, flash_out, outgoing, release, active):
        node = self._state.node_id
        result = {
            'sent': [],
            'me': node,
            'refused': '',
            'settingsSent': [],
            'settings': {},
            'settingsPending': [scope for scope, blob in outgoing if blob],
        }
        for record in changes:
            code, body = self._state.put_camera(node, record)
            if code == 200:
                result['sent'].append(body['camera'])
        if flash_out is not None:
            code, body = self._state.put_flash(node, flash_out)
            if code == 200:
                result['flash'] = (flash_out['marks'], body)
        for scope, blob in outgoing:
            if blob and self._state.put_settings(node, scope, blob)[0] == 200:
                result['settingsSent'].append((scope, blob))
        for scope, _ in self._files:
            result['settings'][scope] = self._state.settings(node, scope)[1]
        code, body = self._state.camera_password(node)
        if code == 200:
            result['cameraPassword'] = body.get('gens')
        code, body = self._state.ssh_keys(node, self._own_ssh_key())
        if code == 200:
            result['sshKeys'] = body.get('keys')
        if release:
            self._state.flight(node, release, False)
        if active:
            code, body = self._state.flight(node, active, True)
            result['refused'] = body.get('flyingBy', '') if code == 409 else ''
        result['cameras'] = self._state.cameras()
        return result

    def _on_synced(self, result):
        self._sync_busy = False
        if 'nameSent' in result:
            self._name_sent = result['nameSent']
        self._my_node = result.get('me') or self._my_node
        marks = getattr(self, 'flash_marks', None)
        if result.get('flash') and marks is not None:
            sent, trust = result['flash']
            marks.synced(self._main_network(), sent, trust)
        passwords = getattr(self, 'camera_passwords', None)
        if result.get('cameraPassword') and passwords is not None:
            passwords.set_group(self._main_network(), result['cameraPassword'])
        if isinstance(result.get('sshKeys'), list):
            self._ssh_keys = (self._main_network(), [str(k) for k in result['sshKeys']])
        for record in result.get('sent') or []:
            self._sync.sent(record)
        files = dict(self._files)
        sent = set()
        for scope, blob in result.get('settingsSent') or []:
            files[scope].sent(blob)
            sent.add(scope)
        # Changes made here that did not reach the server are never overwritten by its older copy;
        # they are sent again at the next sync.
        unsent = set(result.get('settingsPending') or []) - sent
        restart = False
        for scope, blob in (result.get('settings') or {}).items():
            if isinstance(blob, dict) and scope in files and scope not in unsent:
                restart = files[scope].incoming(blob) or restart
        cameras = result.get('cameras')
        if cameras is not None:
            self._sync.apply(cameras, me=self._my_node)
            me = self._my_node
            self._flights = {c['id']: c['flyingBy'] for c in cameras if c.get('flyingBy') and c.get('flyingNode') != me}
        if result.get('refused'):
            self._message = 'Камеру вже взяв для польоту ' + result['refused'] + '.'
        # Servers joined before the owner's name was sent learn it here.
        known = self._account.server_info()
        fresh = {k: v for k, v in (result.get('server') or {}).items() if v and known.get(k) != v}
        if fresh and self._account.mode == 'member':
            self._account.update_server(**fresh)
        if restart:
            self._restart_pending = True
        if self._restart_pending and not self._flying and not self._account.inFlight:
            # Settings from another station of this pilot or group take effect after a restart.
            self._restart_pending = False
            self.restartRequested.emit()
        self.changed.emit()

    def _own_ssh_key(self) -> str:
        key = getattr(self, 'ssh_key', None)
        try:
            return key.public_line() if key is not None else ''
        except Exception:  # noqa: BLE001 - no key store: nothing to publish
            return ''

    def station_keys(self):
        """The SSH keys of the group's current stations (audit 2026-12-15, №5), for the group's cameras with our
        firmware; None when this station is in no group or has not heard the list from the group's server yet (then
        nothing on a camera is touched)."""
        known = getattr(self, '_ssh_keys', None)
        main = self._main_network()
        if not known or not main or known[0] != main or not self._in_group_any():
            return None
        return list(known[1])

    def rotate_camera_password(self):
        """«Втрачено» in a group: a new group password at once (the lost camera knows the old one); the other stations
        get it at their next sync. Blocking: call it in a thread. True when the new one is here."""
        main = self._main_network()
        passwords = getattr(self, 'camera_passwords', None)
        if not main or passwords is None:
            return False
        try:
            if self._account.mode == 'owner':
                code, body = self._state.camera_password(self._state.node_id, rotate=True)
            else:
                code, body = http_json('POST', self._server_url('/v1/camera-password/rotate'), {'rotate': True})
        except (OSError, ValueError, KeyError):
            return False
        if code != 200 or not isinstance(body, dict):
            return False
        passwords.set_group(main, body.get('gens'))
        return True

    def set_camera_password(self, password):
        """The owner's own camera password (camera_passwords.setOwnPassword) becomes the group's when this station
        runs the group's server; the other stations get it at their next sync. True when it is the group's now."""
        main = self._main_network()
        passwords = getattr(self, 'camera_passwords', None)
        if not main or passwords is None or self._account.mode != 'owner':
            return False
        try:
            code, body = self._state.camera_password(self._state.node_id, password=password)
        except (OSError, ValueError, KeyError):
            return False
        if code != 200 or not isinstance(body, dict):
            return False
        passwords.set_group(main, body.get('gens'))
        return True

    def remove_camera_wireguard(self, device_id):
        """«Втрачено» on a member's station: the group's server station takes the camera's key off its WireGuard hub.
        'closed', 'failed' or 'no-group' (not a member: the hub is this PC, wireguard_hub does it). Blocking."""
        if self._account.mode != 'member' or not self._main_network():
            return 'no-group'
        try:
            status, _ = http_json('POST', self._server_url('/v1/camera-wg/remove'), {'camera': str(device_id)})
        except (OSError, ValueError, KeyError):
            return 'failed'
        return 'closed' if status == 200 else 'failed'

    # --- the group's WireGuard hub (on the server's PC), for this member station -----------------------------
    def _member_post(self, path, body):
        if self._account.mode != 'member' or not self._main_network():
            return None
        try:
            status, answer = http_json('POST', self._server_url(path), body, timeout=WG_TIMEOUT_S)
        except (OSError, ValueError, KeyError):
            return None
        if not isinstance(answer, dict):
            return None
        return answer if status == 200 else {'error': str(answer.get('error', '')), 'hub': str(answer.get('hub', ''))}

    def wireguard_station(self, key):
        """This station's place on the group's hub ({address, hubKey, endpoints, sig, reach}) or None. Blocking. The
        place it was given when it joined (the tunnel is its only way to the server), the hub's newest addresses asked
        over the tunnel."""
        if not self._wireguard_member():
            return None
        wg = dict(self._account.server_info().get('wg') or {})
        if not wg.get('address'):
            return None
        answer = {'address': wg['address'], 'hubKey': wg.get('hubKey', ''), 'endpoints': wg.get('endpoints') or []}
        try:
            status, info = http_json('GET', self._server_url('/v1/wg/info'), timeout=5)
        except (OSError, ValueError):
            status, info = 0, {}
        if status == 200 and isinstance(info, dict) and info.get('hubKey') == answer['hubKey']:
            answer.update(endpoints=info.get('endpoints') or answer['endpoints'], sig=info.get('sig', ''))
            answer['reach'] = info.get('reach') or {}
            fresh = [str(e) for e in answer['endpoints']][:8]
            if fresh and fresh != wg.get('endpoints'):
                wg['endpoints'] = fresh
                self._account.update_server(wg=wg)
        return answer

    def wireguard_camera(self, device_id, key, has=None):
        """A camera of this station onto the group's hub ({address, hubKey, endpoints, sig, meetHub}) or None.
        Blocking. ``has``: the hub's rendezvous id in that camera's config now ('' none; None = not looked at)."""
        body = {'camera': str(device_id), 'key': str(key)}
        if has is not None:
            body['meetHas'] = str(has)
        return self._member_post('/v1/camera-wg', body)

    def wireguard_hub_endpoint(self):
        """Where this station dials the hub: the hub's address that answered (the next one after the hub stops
        answering)."""
        if not self._wireguard_member():
            return ''
        wg = self._account.server_info().get('wg') or {}
        points = list(wg.get('endpoints') or [])
        return wg.get('endpoint') if wg.get('endpoint') in points else (points[0] if points else '')

    # --- what QML sees -------------------------------------------------------------------------
    @Property(str, notify=changed)
    def role(self):
        return self._account.mode if self._account.mode in ('owner', 'member') else ''

    @Property(str, notify=changed)
    def status(self):
        return self._status

    @Property(str, notify=changed)
    def message(self):
        return self._message or STATE_TEXT.get(self._status, '')

    @Property(str, notify=changed)
    def serverName(self):
        if self._account.mode == 'owner':
            return self._state.data.get('name', '')
        return self._account.server_info().get('name', '')

    @Property(str, notify=changed)
    def inviteCode(self):
        return self._state.invite() if self._account.mode == 'owner' else ''

    @Property('QVariantList', notify=changed)
    def requests(self):
        return plain(self._state.pending()) if self._account.mode == 'owner' else []

    @Property('QVariantList', notify=changed)
    def members(self):
        return plain(self._state.members()) if self._account.mode == 'owner' else []

    @Property('QVariantList', notify=changed)
    def pilots(self):
        return plain(self._state.pilots()) if self._account.mode == 'owner' else []

    @Property('QVariantMap', notify=changed)
    def flights(self):
        return plain(self._flights)

    @Property(str, notify=changed)
    def networkKind(self):
        return self.network_kind() if self._account.mode in ('owner', 'member') else ''

    @Property(str, notify=changed)
    def wireguardState(self):
        """A WireGuard group: 'ok' (works), 'bad' (does not answer), 'checking'; '' otherwise (owner, 2026-12-07)."""
        return self._wireguard_status()[0]

    @Property(str, notify=changed)
    def wireguardText(self):
        return self._wireguard_status()[1]

    def _wireguard_status(self):
        if not self._in_group_any():
            return '', ''
        hub = self.wireguard_hub
        if self._account.mode == 'owner':
            if hub is None or hub.state != 'ready':
                return 'bad', 'не відповідає: ' + (hub.message if hub is not None else 'хаба немає')
            reach = hub.reach or {}
            if reach.get('state') and not reach.get('ok'):
                return 'bad', 'станції й дрони не дістануться з інтернету: ' + str(reach.get('message') or '')
            return 'ok', 'працює' + (' · ' + str(reach.get('message')) if reach.get('message') else '')
        if self._ping_ms > 0:
            return 'ok', f'працює · {self._ping_ms} мс до сервера групи'
        if self._ping_ms == -2:
            return 'bad', 'не відповідає: сервер групи недоступний через WireGuard'
        return 'checking', 'перевіряю…'

    # --- owner actions ---------------------------------------------------------------------------
    @Slot(str)
    def approve(self, request_id):
        self._state.decide(request_id, True)
        self.changed.emit()

    @Slot(str)
    def decline(self, request_id):
        self._state.decide(request_id, False)
        self.changed.emit()

    @Slot(str)
    def removeMember(self, node):
        self._state.remove(node)
        self.changed.emit()

    @Slot(str)
    def removePilot(self, email):
        self._state.remove_pilot(email)
        self.changed.emit()

    @staticmethod
    def _change_password(mode, state, url, old, new):
        """Change this pilot's password on the group server (blocking: a worker thread); '' or a plain reason."""
        if len(new) < MIN_PASSWORD:
            return ERRORS['password-short']
        if mode == 'owner':
            code, body = state.change_password(state.node_id, old, new)
        elif url:
            try:
                code, body = http_json('POST', url, {'old': old, 'new': new})
            except (OSError, ValueError):
                return 'Сервер групи не відповідає.'
        else:
            return 'Станція не в групі.'
        return '' if code == 200 else ERRORS.get(body.get('error'), 'Не вдалося змінити пароль.')

    @Slot()
    def newInviteCode(self):
        self._state.new_code()
        self.changed.emit()

    @Slot()
    def copyInviteCode(self):
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.instance() is not None and self.inviteCode:
            QGuiApplication.clipboard().setText(self.inviteCode)

    def shutdown(self):
        self._sync_timer.stop()
        if self._flying and self._in_group() and self._account.mode == 'owner':
            self._state.flight(self._state.node_id, self._flying, False)
        self._timer.stop()
        if self._join is not None:
            self._join.cancelled = True
        if self._server is not None:
            self._server.shutdown()
            self._server = None
