"""The group server or the group membership of the active account, for QML.

Owner: the station creates its group's networks once, lets the lobby in, serves join requests
and shows them to the owner to approve. Member: the station joins with the invitation code and
waits for the owner's approval; the state is kept in the account, so a restart continues.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import time

import zerotier_local as zt
from group_client import GroupJoin, http_json
from group_server import PORT, GroupServerState, start_http
from group_sync import GroupSync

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
}


class GroupRuntime(QObject):
    changed = Signal()
    _report = Signal(str, str, str)
    _created = Signal(str)
    _joined = Signal(object)
    _synced = Signal(object)
    _cameraJoined = Signal(str, object)

    def __init__(self, account, local, state_path, serve=True, run_async=True, interval_ms=3000, parent=None):
        super().__init__(parent)
        self._account = account
        self._local = local
        self._serve = serve
        self._run_async = run_async
        self._server = None
        self._join = None
        self._state = GroupServerState(state_path, local)
        self._status = ''
        self._message = ''
        self._report.connect(self._on_report)
        self._created.connect(self._on_created)
        self._joined.connect(self._on_joined)
        self._synced.connect(self._on_synced)
        self._cameraJoined.connect(self._on_camera_joined)
        self._devices = None
        self._connections = None
        self._join_camera = None
        self._sync = None
        self._flights = {}
        self._flying = ''
        self._sync_busy = False
        self._camera_tries = {}
        self._my_node = ''
        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(5000)
        self._sync_timer.timeout.connect(self.syncNow)
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._tick)
        account.changed.connect(self._account_changed)

    def _work(self, fn):
        if self._run_async:
            threading.Thread(target=fn, daemon=True).start()
        else:
            fn()

    # --- start and account changes ----------------------------------------------
    @Slot()
    def start(self):
        self._account_changed()

    def _account_changed(self):
        mode = self._account.mode
        if self._sync is not None and not self._sync_timer.isActive():
            self._sync_timer.start()
        if mode == 'owner':
            if self._state.ready:
                self._status = 'ready'
                self._start_server()
            elif self._status not in ('creating', 'failed'):
                self._create()
        elif mode == 'member':
            server = self._account.server_info()
            if server.get('status') == 'approved':
                self._status = 'approved'
            elif self._join is None and server.get('code') and server.get('status') != 'declined':
                self._start_join(server)
        self.changed.emit()

    # --- owner ---------------------------------------------------------------------
    def _create(self):
        self._status, self._message = 'creating', STATE_TEXT['creating']
        name = self._account.server_info().get('name') or ''
        owner = {'callsign': self._account.callsign, 'email': self._account.email}

        def work():
            self._created.emit(self._state.create(name, owner))

        self._work(work)

    def _on_created(self, error):
        if error:
            self._status, self._message = 'failed', error
        else:
            self._status, self._message = 'ready', STATE_TEXT['ready']
            self._start_server()
        self.changed.emit()

    def _start_server(self):
        if self._serve and self._server is None:
            try:
                self._server = start_http(self._state)
            except OSError:
                self._message = 'Не вдалося відкрити сервер групи на цьому комп’ютері.'
        self._timer.start()

    def _tick(self):
        if self._account.mode == 'owner' and self._state.ready:
            self._work(self._state.admit_lobby)
            # Join requests arrive on the server's own thread: show them as soon as they come.
            seen = (tuple(r['requestId'] for r in self._state.pending()), len(self._state.members()))
            if seen != getattr(self, '_seen', None):
                self._seen = seen
                self.changed.emit()

    # --- member --------------------------------------------------------------------
    def _start_join(self, server):
        self._join = GroupJoin(self._local)
        profile = {
            'callsign': self._account.callsign,
            'email': self._account.email,
            'stationName': self._account.stationName,
        }

        def report(state, message, request_id=''):
            self._report.emit(state, message, request_id)

        def work():
            self._joined.emit(self._join.run(server['code'], profile, report, server.get('requestId', '')))

        self._work(work)

    def _on_report(self, state, message, request_id):
        self._status, self._message = state, message
        if request_id:
            self._account.update_server(requestId=request_id, status='pending')
        self.changed.emit()

    def _on_joined(self, result):
        self._join = None
        if result.get('status') == 'approved':
            self._account.update_server(
                status='approved',
                mainNetwork=result['mainNetwork'],
                serverNode=result['serverNode'],
                name=result.get('serverName', ''),
            )
        elif result.get('status') == 'declined':
            self._account.update_server(status='declined')
        self.changed.emit()

    @Slot()
    def retryJoin(self):
        if self._account.mode == 'member' and self._join is None:
            server = self._account.server_info()
            if server.get('status') != 'approved':
                self._account.update_server(status='pending', requestId='')
                self._start_join(self._account.server_info())

    # --- what QML sees ---------------------------------------------------------------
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
        return self._state.pending() if self._account.mode == 'owner' else []

    @Property('QVariantList', notify=changed)
    def members(self):
        return self._state.members() if self._account.mode == 'owner' else []

    # --- owner actions ------------------------------------------------------------------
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

    @Slot()
    def newInviteCode(self):
        self._state.new_code()
        self.changed.emit()

    @Slot()
    def copyInviteCode(self):
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication.instance()
        if app is not None and self.inviteCode:
            QGuiApplication.clipboard().setText(self.inviteCode)

    @Slot()
    def retryCreate(self):
        if self._account.mode == 'owner' and not self._state.ready:
            self._status = ''
            self._create()
            self.changed.emit()

    # --- the group's cameras ---------------------------------------------------------------
    def attach(self, devices, connections, join_camera=None):
        """Cameras of this station, their addresses, and how to put a camera into a network."""
        self._devices = devices
        self._connections = connections
        self._join_camera = join_camera
        self._sync = GroupSync(devices, connections.links_for, connections.apply_links)

    def _in_group(self):
        if self._sync is None:
            return False
        if self._account.mode == 'owner':
            return self._state.ready
        return self._account.mode == 'member' and self._account.server_info().get('status') == 'approved'

    def _main_network(self):
        if self._account.mode == 'owner':
            return self._state.data.get('mainNetwork', '')
        return self._account.server_info().get('mainNetwork', '')

    def _server_url(self, path):
        info = self._account.server_info()
        address = zt.rfc4193_address(info['mainNetwork'], info['serverNode'])
        return f'http://[{address}]:{PORT}{path}'

    @Slot()
    def syncNow(self):
        if not self._in_group() or self._sync_busy:
            return
        active = getattr(self._devices, 'activeId', '') or ''
        release = self._flying if self._flying and self._flying != active else ''
        self._flying = active
        changes = self._sync.changes()
        if self._account.mode == 'owner':
            node = self._state.node_id
            sent = []
            for record in changes:
                code, body = self._state.put_camera(node, record)
                if code == 200:
                    sent.append(body['camera'])
            if release:
                self._state.flight(node, release, False)
            refused = ''
            if active:
                code, body = self._state.flight(node, active, True)
                refused = body.get('flyingBy', '') if code == 409 else ''
            self._on_synced({'sent': sent, 'cameras': self._state.cameras(), 'me': node, 'refused': refused})
            return
        self._sync_busy = True

        def work():
            result = {'sent': [], 'cameras': None, 'me': self._my_node, 'refused': ''}
            try:
                if not result['me']:
                    result['me'] = self._local.snapshot().get('nodeId', '')
                for record in changes:
                    code, body = http_json('POST', self._server_url('/v1/cameras'), {'camera': record})
                    if code == 200:
                        result['sent'].append(body.get('camera') or record)
                if release:
                    http_json('POST', self._server_url('/v1/flight'), {'cameraId': release, 'active': False})
                if active:
                    code, body = http_json('POST', self._server_url('/v1/flight'), {'cameraId': active, 'active': True})
                    result['refused'] = body.get('flyingBy', '') if code == 409 else ''
                code, body = http_json('GET', self._server_url('/v1/cameras'))
                if code == 200:
                    result['cameras'] = body.get('cameras') or []
            except (OSError, ValueError, KeyError):
                pass
            self._synced.emit(result)

        self._work(work)

    def _on_synced(self, result):
        self._sync_busy = False
        self._my_node = result.get('me') or self._my_node
        for record in result.get('sent') or []:
            self._sync.sent(record)
        cameras = result.get('cameras')
        if cameras is not None:
            self._sync.apply(cameras)
            me = self._my_node
            self._flights = {c['id']: c['flyingBy'] for c in cameras if c.get('flyingBy') and c.get('flyingNode') != me}
        if result.get('refused'):
            self._message = 'Камеру вже взяв для польоту ' + result['refused'] + '.'
        self._join_cameras()
        self.changed.emit()

    def _join_cameras(self):
        """Put the group's cameras that answer on the local network into the group's network."""
        main = self._main_network()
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

    @Property('QVariantMap', notify=changed)
    def flights(self):
        """Cameras other pilots of the group fly right now: camera ID -> call sign."""
        return dict(self._flights)

    @Property(bool, notify=changed)
    def inGroup(self):
        return self._in_group()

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
