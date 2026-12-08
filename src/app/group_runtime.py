"""The group of the active account, for QML: create a server, join or sign in, keep cameras and
settings the same on every station of the group, lock a camera in flight, and move the server.

Owner: the station is the group's server (group_server). Member: the station talks to it over
the group's ZeroTier network. Setting up a new account happens before the station switches to it,
so the password typed in the wizard is used at once and never stored.
"""

from __future__ import annotations

import json
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import app_paths
import zerotier_local as zt
from group_client import GroupJoin, WireGuardJoin, http_json
from group_server import MIN_PASSWORD, NO_CONTROLLER, PORT, WIREGUARD, ZEROTIER, GroupServerState, start_http
from group_sync import GroupSync
from qml_safe import plain
from settings_sync import GROUP, PERSONAL, FileSet

WG_TIMEOUT_S = 45  # the hub applies a key through its SYSTEM task (up to ~30 s)
WG_PING_EVERY_MS = 15000  # a WireGuard group: is the hub (the group server) answering?
WG_SWITCH_AFTER = 3  # failed checks before the station tries the hub's next address
CAMERA_JOIN_RETRY_S = 600
STATE_TEXT = {
    '': '',
    'creating': 'Створюю сервер групи і його мережу…',
    'ready': 'Сервер групи працює',
    'joining': 'Підключаюся до сервера групи…',
    'waiting': 'Чекаємо, поки власник сервера погодить',
    'approved': 'Ви в групі',
    'declined': 'Власник сервера відхилив запит',
    'failed': 'Не вдалося',
    'moving': 'Переношу сервер групи на цю станцію…',
}
ERRORS = {
    'password': 'Неправильний пароль для цієї пошти.',
    'password-short': 'Пароль має бути щонайменше з 8 символів.',
}


def round_trip_ms(address, port, timeout=2.0):
    """How long a connection to the group server takes, in ms; None when it does not answer."""
    import socket
    import time as _time

    start = _time.monotonic()
    try:
        with socket.create_connection((address, port), timeout=timeout):
            return max(1, round((_time.monotonic() - start) * 1000))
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
    _cameraJoined = Signal(str, object)
    _moved = Signal(str)
    _probed = Signal(object)
    _pinged = Signal(int)
    _switched = Signal(str)
    _netMoved = Signal(object)
    _ztNeeded = Signal()

    def __init__(
        self,
        account,
        local,
        state_path=None,
        serve=True,
        run_async=True,
        interval_ms=3000,
        vault=None,
        probe=None,
        parent=None,
        zerotier_setup=None,
    ):
        super().__init__(parent)
        # ZeroTier 1.16+ cannot create the group's networks: the station puts 1.14.2 in its place by itself
        # (one Windows «Так») and creates the group again, once.
        self._zt_setup = zerotier_setup
        self._zt_retry = False
        if zerotier_setup is not None:
            zerotier_setup.changed.connect(self._on_zt_setup)
        self._vault = vault
        self.flash_marks = None  # flash_mark.FlashRegistry, set by main
        self._account = account
        self._local = local
        self._serve = serve
        self._run_async = run_async
        self._server = None
        self._join = None
        self._state_path = state_path
        self._state = GroupServerState(self._path_for(account.activeId), local, vault=vault)
        self._state_id = account.activeId  # the server self._state belongs to
        account.own_group_networks = self._own_group_networks
        account.this_node = lambda: self._local.snapshot().get('nodeId', '')
        self._status = ''
        self._message = ''
        self._devices = None
        self._connections = None
        self._join_camera = None
        self._sync = None
        self._files = []
        self._flights = {}
        self._flying = ''
        self._sync_busy = False
        self._camera_tries = {}
        self._my_node = ''
        self._transfer_offered = False
        self._restart_pending = False
        self._probe = probe or reachable
        self._ping = round_trip_ms
        self._ping_ms = -1
        self._pinging = False
        self._pinged.connect(self._on_pinged)
        self._server_states = {}
        self._probing = False
        self._probed.connect(self._on_probed)
        self.wireguard_hub = None  # wireguard_hub.WireGuardHub, set by main (a WireGuard group, owner 2026-12-07)
        self._wg_fails = 0
        self._wg_timer = QTimer(self)
        self._wg_timer.setInterval(WG_PING_EVERY_MS)
        self._wg_timer.timeout.connect(self._wg_check)
        # One-shot timers are the runtime's own children (never QTimer.singleShot with a callable): they die with it, so
        # nothing is left queued for an object that is gone (a crash at the next event loop on Linux, 2026-12-07).
        self._wg_soon = self._one_shot(0, self._update_wg_timer)
        self._wg_first = self._one_shot(2000, self._wg_check)
        self._report.connect(self._on_report)
        self._switched.connect(self._on_switched)
        self._netMoved.connect(self._on_net_moved)
        self._ztNeeded.connect(self._fix_zerotier)
        self._net_busy = False
        self._net_next = 0.0
        self._switching = False
        self._created.connect(self._on_created)
        self._joined.connect(self._on_joined)
        self._synced.connect(self._on_synced)
        self._cameraJoined.connect(self._on_camera_joined)
        self._moved.connect(self._on_moved)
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
        elif self.network_kind() == WIREGUARD and self._account.mode == 'owner':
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
            elif a['mode'] == 'member' and server.get('status') == 'approved' and server.get('network') == WIREGUARD:
                if not a['active']:
                    continue  # this PC's tunnel points at the active group's hub only
                import wireguard_hub

                states[a['id']] = self._server_states.get(a['id']) or 'checking'
                targets.append((a['id'], wireguard_hub.HUB_IP))
            elif a['mode'] == 'member' and server.get('status') == 'approved' and server.get('mainNetwork'):
                try:
                    address = zt.rfc4193_address(server['mainNetwork'], server['serverNode'])
                except (KeyError, ValueError):
                    continue
                states[a['id']] = self._server_states.get(a['id']) or 'checking'
                targets.append((a['id'], address))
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
    @Slot(result=bool)
    def leaveServer(self):
        """Leave the current server (a member) or delete the own group (the owner), then restart on
        another account. The station leaves the group's ZeroTier network."""
        if self._flying or self._account.inFlight:
            return False
        if self._wireguard_member() and self.wireguard_hub is not None:
            self.wireguard_hub.leave_group_tunnel()
        main = self._zt_network()
        if self._server is not None:
            self._server.shutdown()
            self._server = None
        if self._account.mode == 'owner':
            # The group is deleted: its networks go from ZeroTier too (owner, 2026-12-05).
            try:
                self._state.delete_networks()
                main = ''
            except Exception:
                pass
        # Another saved server of this station using the same network (a second record of the same
        # group) keeps it: leaving it would cut that group off too (owner, 2026-12-05).
        if main and self._account.server_using_network(main, skip_id=self._account.activeId) is None:
            try:
                self._local.leave(main)
            except Exception:
                pass
        return self._account.leaveCurrent()

    @Slot(str, result=bool)
    def removeServer(self, server_id):
        """Delete a saved server from the list without moving to it (owner, 2026-12-06, «А»): an own group is
        deleted with its ZeroTier networks, another's group is left; a network another saved server of this
        station uses is never touched (owner, 2026-12-05)."""
        if self._flying or self._account.inFlight or not server_id or server_id == self._account.activeId:
            return False
        s = next((x for x in self._account.all_servers() if x.get('id') == server_id), None)
        if s is None:
            return False
        networks = self._account.networks_of(s)
        shared = any(self._account.server_using_network(n, skip_id=server_id) is not None for n in networks)
        if not shared:
            if s.get('mode') == 'owner':
                try:
                    GroupServerState(self._path_for(server_id), self._local, vault=self._vault).delete_networks()
                except Exception:
                    pass
            for network in networks:
                try:
                    self._local.leave(network)
                except Exception:
                    pass
        return self._account.remove_other(server_id)

    @Slot(result=bool)
    def leaveAllServers(self):
        """Leave every server of the account (the account stays): the station leaves each group's
        network; an own server stops (the group goes away unless handed over first)."""
        if self._flying or self._account.inFlight:
            return False
        if self._server is not None:
            self._server.shutdown()
            self._server = None
        for s in self._account.servers:
            network = (self._account.entry(s['id']).get('server') or {}).get('mainNetwork', '')
            if s['mode'] == 'owner' and s['id'] != self._account.activeId:
                network = GroupServerState(self._path_for(s['id']), self._local, vault=self._vault).data.get(
                    'mainNetwork', ''
                )
            elif s['mode'] == 'owner':
                network = self._state.data.get('mainNetwork', '')
            if s['mode'] == 'owner':
                # An own group goes away: its networks go from ZeroTier too (owner, 2026-12-05).
                try:
                    state = (
                        self._state
                        if s['id'] == self._account.activeId
                        else GroupServerState(self._path_for(s['id']), self._local, vault=self._vault)
                    )
                    state.delete_networks()
                    network = ''
                except Exception:
                    pass
            if network:
                try:
                    self._local.leave(network)
                except Exception:
                    pass
        return self._account.leave_all()

    def _rejoin_own_network(self):
        """The group's own station is always in its main network: left by mistake (owner, 2026-12-05)
        or by hand in ZeroTier, it joins again by itself."""
        main = self._state.data.get('mainNetwork', '')
        if not main:
            return
        snap = self._local.snapshot()
        if snap.get('service') in ('ok', 'offline') and main.lower() not in snap.get('networks', {}):
            self._local.join(main)

    def _own_group_networks(self, server_id):
        if server_id == self._state_id:
            data = self._state.data
        else:
            try:
                data = json.loads(self._path_for(server_id).read_text(encoding='utf-8'))
            except (OSError, ValueError):
                return set()
        if not isinstance(data, dict):
            return set()
        return {str(data.get(k) or '').lower() for k in ('mainNetwork', 'lobbyNetwork')} - {''}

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

    def _create(self, account_id, entry, password, imported=None):
        self._status, self._message = (
            ('moving' if imported else 'creating'),
            STATE_TEXT['moving' if imported else 'creating'],
        )
        state = (
            self._state
            if account_id == self._account.activeId
            else GroupServerState(self._path_for(account_id), self._local, vault=self._vault)
        )
        owner = {'callsign': entry.get('callsign', ''), 'email': entry.get('email', '')}
        name = (entry.get('server') or {}).get('name', '')
        wireguard = not imported and (entry.get('server') or {}).get('network') == WIREGUARD
        hub = self.wireguard_hub

        self._made = state

        def work():
            if wireguard:
                # No ZeroTier (owner, 2026-12-07): the hub on this PC first (Windows asks once, «Так»).
                if hub is None or not hub.ensure_ready():
                    self._created.emit(
                        account_id,
                        'WireGuard на цьому ПК не налаштовано. Натисніть «Спробувати ще» і погодьтеся («Так») у вікні Windows.',
                    )
                    return
                self._created.emit(account_id, state.create_wireguard(name, owner, password))
                return
            self._created.emit(account_id, state.create(name, owner, password, imported))

        self.changed.emit()
        self._work(work)

    def _on_created(self, account_id, error):
        setup = self._zt_setup
        if error == NO_CONTROLLER and setup is not None and setup.canInstall and not self._zt_retry:
            self._zt_retry = True
            self._status = 'creating'
            setup.fix('no-controller')
            self._message = setup.message or NO_CONTROLLER
            self.changed.emit()
            return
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
        return self.makeGroupWith(name, ZEROTIER)

    @Slot(str, str, result=str)
    def makeGroupWith(self, name, network):
        """makeGroup with the group's network chosen in «Мережа групи» (owner, 2026-12-07)."""
        if self._flying:
            return 'Під час польоту недоступно.'
        error = self._account.makeGroup(name)
        if not error:
            self._account.update_server(network=WIREGUARD if network == WIREGUARD else ZEROTIER)
            self.setUp(self._account.activeId, '')
        return error

    @Slot(str)
    def retryCreate(self, password):
        if self._account.mode == 'owner' and not self._state.ready:
            self._zt_retry = False  # the pilot asked again: ZeroTier may be replaced again
            self.setUp(self._account.activeId, password)

    def _on_zt_setup(self):
        if not self._zt_retry or self._status != 'creating':
            return
        state = self._zt_setup.state
        if state == 'done':
            self._message = 'ZeroTier 1.14.2 встановлено. Створюю мережу групи…'
            self.changed.emit()
            # The service needs a few seconds to come up with its controller.
            QTimer.singleShot(10000, self, lambda: self.setUp(self._account.activeId, ''))
        elif state == 'failed':
            self._status, self._message = 'failed', self._zt_setup.message
            self.changed.emit()
        elif self._zt_setup.message:
            self._message = self._zt_setup.message
            self.changed.emit()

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
            self._work(self._state.admit_lobby)
            if time.monotonic() - getattr(self, '_rejoin_at', -1e9) >= 30:
                self._rejoin_at = time.monotonic()
                self._work(self._rejoin_own_network)
                if self._state.data.get('wgOld') or self._state.data.get('ztOld'):
                    self._work(self._state.switch_cleanup)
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
        import invite_code

        self._join = (
            WireGuardJoin(self.wireguard_hub) if invite_code.is_wireguard(server['code']) else GroupJoin(self._local)
        )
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
        if result.get('status') == 'approved' and result.get('network') == WIREGUARD:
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
        elif result.get('status') == 'approved':
            self._account.update_server_for(
                account_id,
                status='approved',
                mainNetwork=result['mainNetwork'],
                serverNode=result['serverNode'],
                name=result.get('serverName', ''),
                owner=result.get('serverOwner', ''),
            )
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
            self.changePassword(old, new)

    # --- the group's cameras and settings --------------------------------------------------------
    def attach(self, devices, connections, join_camera=None, data_folder=None):
        self._devices = devices
        self._connections = connections
        self._join_camera = join_camera
        self._sync = GroupSync(devices, connections.links_for, connections.apply_links)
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
        """'zerotier' or 'wireguard': the network of the current group (owner, 2026-12-07)."""
        if self._account.mode == 'owner':
            return self._state.network
        if self._account.mode == 'member':
            info = self._account.server_info()
            if info.get('network') in (WIREGUARD, ZEROTIER):
                return info['network']
            import invite_code

            return WIREGUARD if invite_code.is_wireguard(info.get('code', '')) else ZEROTIER
        return ''

    def _wireguard_member(self):
        return self._account.mode == 'member' and self._account.server_info().get('network') == WIREGUARD

    def _zt_network(self):
        """The group's ZeroTier network ('' for a WireGuard group)."""
        if self._account.mode == 'owner':
            return self._state.data.get('mainNetwork', '')
        return self._account.server_info().get('mainNetwork', '')

    def _main_network(self):
        """The group's id: its ZeroTier network, or «wg-<server node>» for a WireGuard group ('' outside a group)."""
        main = self._zt_network()
        if main:
            return main
        if self._account.mode == 'owner' and self._state.wireguard and self._state.ready:
            return 'wg-' + self._state.node_id
        if self._wireguard_member():
            info = self._account.server_info()
            return 'wg-' + str(info.get('serverNode') or '') if info.get('status') == 'approved' else ''
        return ''

    def _server_address(self):
        if self._wireguard_member():
            import wireguard_hub

            return wireguard_hub.HUB_IP
        try:
            info = self._account.server_info()
            return zt.rfc4193_address(info['mainNetwork'], info['serverNode'])
        except (KeyError, ValueError, TypeError):
            return ''

    def _server_url(self, path):
        if self._wireguard_member():
            import wireguard_hub

            return f'http://{wireguard_hub.HUB_IP}:{PORT}{path}'
        info = self._account.server_info()
        address = zt.rfc4193_address(info['mainNetwork'], info['serverNode'])
        return f'http://[{address}]:{PORT}{path}'

    def _update_wg_timer(self):
        wanted = self.network_kind() == WIREGUARD and self._in_group_any()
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
        # The station's public flash key and its new marks (flash_mark): the group trusts cameras its stations flashed.
        marks = getattr(self, 'flash_marks', None)
        flash_out = marks.outgoing() if marks is not None else None
        # The group's settings are the owner's: a member's station only receives them.
        outgoing = [
            (scope, fs.outgoing() if scope != 'group' or self._account.mode == 'owner' else None)
            for scope, fs in self._files
        ]
        if self._account.mode == 'owner' and self._state.moved_to():
            self._owner_follow_move()
            return
        if self._account.mode == 'owner':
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
            if release:
                self._state.flight(node, release, False)
            if active:
                code, body = self._state.flight(node, active, True)
                result['refused'] = body.get('flyingBy', '') if code == 409 else ''
            result['cameras'] = self._state.cameras()
            self._on_synced(result)
            return
        self._sync_busy = True

        def work():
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
                if not result['me']:
                    result['me'] = self._local.snapshot().get('nodeId', '')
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
                if release:
                    http_json('POST', self._server_url('/v1/flight'), {'cameraId': release, 'active': False})
                if active:
                    code, body = http_json('POST', self._server_url('/v1/flight'), {'cameraId': active, 'active': True})
                    result['refused'] = body.get('flyingBy', '') if code == 409 else ''
                code, body = http_json('GET', self._server_url('/v1/cameras'))
                if code == 200:
                    result['cameras'] = body.get('cameras') or []
                    result['movedTo'] = body.get('movedTo') or {}
                    result['transferOffered'] = bool(body.get('transferOffered'))
                    result['net'] = {k: body.get(k) for k in ('network', 'wg', 'mainNetwork', 'serverNode')}
                    result['server'] = {
                        'name': str(body.get('serverName') or '')[:40],
                        'owner': str(body.get('serverOwner') or '')[:40],
                    }
            except (OSError, ValueError, KeyError):
                pass
            self._synced.emit(result)

        self._work(work)

    def _on_synced(self, result):
        self._sync_busy = False
        self._my_node = result.get('me') or self._my_node
        marks = getattr(self, 'flash_marks', None)
        if result.get('flash') and marks is not None:
            sent, trust = result['flash']
            marks.synced(self._main_network(), sent, trust)
        passwords = getattr(self, 'camera_passwords', None)
        if result.get('cameraPassword') and passwords is not None:
            passwords.set_group(self._main_network(), result['cameraPassword'])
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
            self._sync.apply(cameras)
            me = self._my_node
            self._flights = {c['id']: c['flyingBy'] for c in cameras if c.get('flyingBy') and c.get('flyingNode') != me}
        if result.get('refused'):
            self._message = 'Камеру вже взяв для польоту ' + result['refused'] + '.'
        self._transfer_offered = bool(result.get('transferOffered'))
        # Servers joined before the owner's name was sent learn it here.
        known = self._account.server_info()
        fresh = {k: v for k, v in (result.get('server') or {}).items() if v and known.get(k) != v}
        if fresh and self._account.mode == 'member':
            self._account.update_server(**fresh)
        if result.get('movedTo'):
            self._follow_move(result['movedTo'])
        elif result.get('net') and self._account.mode == 'member':
            self._follow_network(result['net'])
        self._join_cameras()
        if restart:
            self._restart_pending = True
        if self._restart_pending and not self._flying:
            # Settings from another station of this pilot or group take effect after a restart.
            self._restart_pending = False
            self.restartRequested.emit()
        self.changed.emit()

    def _join_cameras(self):
        main = self._zt_network()  # a WireGuard group's cameras use the hub, never ZeroTier
        if not main or self._join_camera is None or self._connections is None:
            return
        now = time.monotonic()
        for record in self._sync.local_records():
            if record.get('archived') or (record.get('links') or {}).get('ztNetwork') == main:
                continue
            if now - self._camera_tries.get(record['id'], -1e9) < CAMERA_JOIN_RETRY_S:
                continue
            self._camera_tries[record['id']] = now
            device_id = record['id']

            def work(device_id=device_id):
                self._cameraJoined.emit(device_id, self._join_camera(device_id, main) or {})

            self._work(work)

    def _on_camera_joined(self, device_id, result):
        if result.get('state') != 'joined':
            return
        node, network = result['node'], result['network']
        if self._account.mode == 'owner':
            ok = self._state.authorize_camera(self._state.node_id, node)[0] == 200
        else:

            def work():
                try:
                    http_json('POST', self._server_url('/v1/camera-node'), {'node': node})
                except (OSError, ValueError, KeyError):
                    pass

            self._work(work)
            ok = True
        if ok:
            self._connections.set_group_zerotier(device_id, network, node)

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

    def remove_camera(self, device_id):
        """«Втрачено»: the camera leaves the group's network (it can no longer reach the stations or the server).
        Returns 'closed', 'failed' or 'no-group' (the camera is not in a group network). Blocking: call it in
        a thread."""
        main = self._zt_network()
        node = self._connections.zerotierNodeFor(device_id) if self._connections is not None else ''
        if not main or not node:
            return 'no-group'
        try:
            if self._account.mode == 'owner':
                return 'closed' if self._state.remove_camera(self._state.node_id, node)[0] == 200 else 'failed'
            status, _ = http_json('POST', self._server_url('/v1/camera-node/remove'), {'node': node})
            return 'closed' if status == 200 else 'failed'
        except (OSError, ValueError, KeyError):
            return 'failed'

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
        """This station's place on the group's hub ({address, hubKey, endpoints, sig, reach}), {error, hub: the hub's
        state there} when it is not set up yet, or None. Blocking. A WireGuard group: the place it was given when
        it joined (the tunnel is its only way to the server), the hub's newest addresses asked over the tunnel."""
        if self._wireguard_member():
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
        return self._member_post('/v1/wg/station', {'key': str(key)})

    def wireguard_camera(self, device_id, key):
        """A camera of this station onto the group's hub ({address, hubKey, endpoints, sig}) or None. Blocking."""
        return self._member_post('/v1/camera-wg', {'camera': str(device_id), 'key': str(key)})

    def wireguard_hub_endpoint(self):
        """Where this station dials the hub: the server's address on the group's ZeroTier network; a WireGuard group:
        the hub's address that answered (the next one after the hub stops answering)."""
        if self._wireguard_member():
            wg = self._account.server_info().get('wg') or {}
            points = list(wg.get('endpoints') or [])
            return wg.get('endpoint') if wg.get('endpoint') in points else (points[0] if points else '')
        try:
            info = self._account.server_info()
            address = zt.rfc4193_address(info['mainNetwork'], info['serverNode'])
        except (OSError, ValueError, KeyError, TypeError):
            return ''
        import wireguard_hub

        return f'[{address}]:{wireguard_hub.PORT}' if address else ''

    # --- switching the group's network (owner, 2026-12-07, point 5) ------------------------------------
    @Slot(str, result=str)
    def switchNetwork(self, network):
        """The owner moves the group to ZeroTier or WireGuard; every station follows by itself at its next sync. The old
        network stays until all have moved. Returns '' (started) or a reason."""
        if self._account.mode != 'owner' or not self._state.ready:
            return 'Це може лише власник групи.'
        if self._flying or self._account.inFlight:
            return 'Під час польоту недоступно.'
        if network not in (WIREGUARD, ZEROTIER) or network == self._state.network or self._switching:
            return ''
        self._switching = True
        self._message = 'Переводжу групу на ' + ('WireGuard' if network == WIREGUARD else 'ZeroTier') + '…'
        self.changed.emit()
        hub, state = self.wireguard_hub, self._state

        def work():
            if network == WIREGUARD:
                if hub is None or not hub.ensure_ready():
                    self._switched.emit('WireGuard на цьому ПК не налаштовано. Спробуйте ще раз і погодьтеся («Так»).')
                    return
                self._switched.emit(state.switch_to_wireguard())
            else:
                self._switched.emit(state.switch_to_zerotier())

        self._work(work)
        return ''

    def _on_switched(self, error):
        self._switching = False
        if error:
            self._message = error
            reports = getattr(self, 'reports', None)
            if reports is not None:
                reports.write('group-network', error, {'detail': self._state.last_problem}, problem=True)
        else:
            self._message = 'Мережу групи змінено: станції перейдуть самі, щойно з’єднаються з сервером.'
            if self._server is not None:  # the listener over the hub (IPv4) opens or stays
                self._server.shutdown()
                self._server = None
            self._start_server()
        self.changed.emit()

    @Property(int, notify=changed)
    def stationsMoving(self):
        """Stations of the group still on the old network while it switches (owner); 0 otherwise."""
        if self._account.mode != 'owner' or not (self._state.data.get('wgOld') or self._state.data.get('ztOld')):
            return 0
        return len(self._state.unmoved())

    @Property(bool, notify=changed)
    def switching(self):
        return self._switching

    def _follow_network(self, net):
        """A member: the group server says its network changed: this station moves by itself."""
        kind = net.get('network')
        now = time.monotonic()
        if self._net_busy or now < self._net_next:
            return
        if kind == WIREGUARD and not self._wireguard_member():
            work = self._move_to_wireguard
        elif kind == ZEROTIER and self._wireguard_member() and net.get('mainNetwork'):
            work = self._move_to_zerotier
        else:
            return
        self._net_busy = True
        self._net_next = now + 120  # a failed try waits; the station never hammers the server

        def run():
            try:
                result = work(net)
            except (OSError, ValueError, KeyError):
                result = None
            self._netMoved.emit(result)

        self._work(run)

    def _move_to_wireguard(self, net):
        import group_client
        import wireguard_hub

        hub = self.wireguard_hub
        if hub is None or not hub.ensure_ready():
            return None
        status, answer = http_json(
            'POST', self._server_url('/v1/wg/station'), {'key': hub.own_key()}, timeout=WG_TIMEOUT_S
        )
        if status != 200 or not isinstance(answer, dict) or not wireguard_hub.station_address(answer.get('address')):
            return None
        points = [str(e) for e in answer.get('endpoints') or [] if wireguard_hub.ENDPOINT.fullmatch(str(e))]
        for endpoint in points:
            wg = {
                'address': answer['address'],
                'hubKey': answer.get('hubKey', ''),
                'endpoints': points[:8],
                'endpoint': endpoint,
            }
            if hub.connect_group(wg) and group_client.WireGuardJoin(hub)._answers():
                return {'network': WIREGUARD, 'wg': wg, 'leave': self._zt_network()}
        return None

    def _move_to_zerotier(self, net):
        snap = self._local.snapshot()
        if snap.get('service') not in ('ok', 'offline'):
            self._ztNeeded.emit()  # one Windows «Так»; the move is tried again in two minutes
            return None
        node = zt.validate_node_id(snap.get('nodeId'))
        status, answer = http_json('POST', self._server_url('/v1/zt/member'), {'node': node}, timeout=15)
        if status != 200 or not isinstance(answer, dict):
            return None
        main = zt.validate_network_id(answer.get('mainNetwork'))
        server = zt.validate_node_id(answer.get('serverNode'))
        self._local.join(main)
        end = time.monotonic() + 90
        while time.monotonic() < end:
            if self._local.snapshot().get('networks', {}).get(main, {}).get('status') == 'OK':
                return {'network': ZEROTIER, 'mainNetwork': main, 'serverNode': server}
            time.sleep(2)
        return None

    def _on_net_moved(self, result):
        self._net_busy = False
        if not result:
            return
        if result['network'] == WIREGUARD:
            old = result.get('leave')
            self._account.update_server(network=WIREGUARD, wg=result['wg'], mainNetwork='')
            if old and self._account.server_using_network(old, skip_id=self._account.activeId) is None:
                try:
                    self._local.leave(old)
                except Exception:
                    pass
        else:
            self._account.update_server(
                network=ZEROTIER, mainNetwork=result['mainNetwork'], serverNode=result['serverNode'], wg={}
            )
            if self.wireguard_hub is not None:
                self._work(self.wireguard_hub.leave_group_tunnel)
        self._net_next = 0.0
        self._message = 'Мережу групи змінено на ' + ('WireGuard.' if result['network'] == WIREGUARD else 'ZeroTier.')
        self._update_wg_timer()
        self.changed.emit()

    def _fix_zerotier(self):
        setup = self._zt_setup
        if setup is not None and setup.canInstall and setup.state not in ('downloading', 'installing'):
            setup.fix('missing')

    # --- moving the server -------------------------------------------------------------------------
    @Slot(str)
    def offerTransfer(self, node):
        if self._account.mode == 'owner' and self._state.offer_transfer(node):
            self._message = 'Чекаємо, поки пілот прийме сервер.'
            self.changed.emit()

    @Slot()
    def cancelTransfer(self):
        self._state.cancel_transfer()
        self.changed.emit()

    @Slot()
    def acceptTransfer(self):
        """This station becomes the group's server; everybody follows by themselves."""
        if self._account.mode != 'member' or not self._transfer_offered:
            return
        account_id = self._account.activeId
        entry = self._account.entry(account_id)
        self._status, self._message = 'moving', STATE_TEXT['moving']
        self.changed.emit()

        def work():
            try:
                code, imported = http_json('GET', self._server_url('/v1/transfer/state'))
                if code != 200:
                    raise OSError('transfer')
                state = GroupServerState(self._path_for(account_id), self._local, vault=self._vault)
                error = state.create(
                    imported.get('name', ''),
                    {'callsign': entry.get('callsign', ''), 'email': entry.get('email', '')},
                    '',
                    imported,
                )
                if error:
                    raise OSError(error)
                code, _ = http_json(
                    'POST',
                    self._server_url('/v1/transfer/done'),
                    {'mainNetwork': state.data['mainNetwork'], 'serverNode': state.node_id},
                )
                self._made = state
                self._moved.emit('' if code == 200 else 'Старий сервер не підтвердив перенесення.')
            except (OSError, ValueError, KeyError) as error:
                self._moved.emit(str(error) if str(error) not in ('transfer', '') else 'Не вдалося перенести сервер.')

        self._work(work)

    def _on_moved(self, error):
        if error:
            self._status, self._message = 'failed', error
        else:
            self._account.update_server_for(self._account.activeId, mode='owner', status='approved')
            self._state = self._made
            self._state_id = self._account.activeId
            self._status, self._message = 'ready', 'Сервер групи тепер на цій станції.'
            self._transfer_offered = False
            self._start_server()
        self.changed.emit()

    def _follow_move(self, moved):
        """The server moved to another station: join its network and talk to it from now on."""
        try:
            network = zt.validate_network_id(moved.get('mainNetwork'))
            node = zt.validate_node_id(moved.get('serverNode'))
        except ValueError:
            return
        if node == self._my_node:
            return
        old = self._main_network()
        self._local.join(network)
        self._account.update_server_for(
            self._account.activeId,
            mode='member',
            status='approved',
            mainNetwork=network,
            serverNode=node,
            name=moved.get('serverName', ''),
            owner=str(moved.get('serverOwner') or '')[:40],
        )
        if old and old != network and self._account.mode == 'member':
            self._message = 'Сервер групи переїхав на іншу станцію.'

    def _owner_follow_move(self):
        moved = self._state.moved_to()
        if moved and self._account.mode == 'owner':
            self._follow_move(moved)
            if self._server is not None:
                self._server.shutdown()
                self._server = None
            self._timer.stop()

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

    @Property(bool, notify=changed)
    def inGroup(self):
        return self._in_group()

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
        if self.network_kind() != WIREGUARD or not self._in_group_any():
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

    @Property(bool, notify=changed)
    def canTransfer(self):
        return self._account.mode == 'owner' and not self._state.wireguard

    @Property(bool, notify=changed)
    def transferOffered(self):
        return self._transfer_offered

    @Property(str, notify=changed)
    def transferTo(self):
        transfer = self._state.data.get('transfer') or {}
        return transfer.get('callsign', '') if transfer.get('state') == 'offered' else ''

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

    @Slot(str, result=str)
    def resetPassword(self, email):
        return self._state.reset_password(email)

    @Slot(str, str, result=str)
    def changePassword(self, old, new):
        """Change this pilot's password on the group server; returns '' or a plain reason."""
        if len(new) < MIN_PASSWORD:
            return ERRORS['password-short']
        if self._account.mode == 'owner':
            code, body = self._state.change_password(self._state.node_id, old, new)
        elif self._in_group():
            try:
                code, body = http_json('POST', self._server_url('/v1/me/password'), {'old': old, 'new': new})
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
