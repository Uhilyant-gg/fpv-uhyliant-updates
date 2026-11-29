"""The group server or the group membership of the active account, for QML.

Owner: the station creates its group's networks once, lets the lobby in, serves join requests
and shows them to the owner to approve. Member: the station joins with the invitation code and
waits for the owner's approval; the state is kept in the account, so a restart continues.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from group_client import GroupJoin
from group_server import GroupServerState, start_http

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

    def shutdown(self):
        self._timer.stop()
        if self._join is not None:
            self._join.cancelled = True
        if self._server is not None:
            self._server.shutdown()
            self._server = None
