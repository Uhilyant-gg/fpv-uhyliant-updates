"""The group of the active account, for QML: create a server, join or sign in, keep cameras and
settings the same on every station of the group, lock a camera in flight.

Owner: the station is the group's server (group_server) and its WireGuard hub (wireguard_hub). Member: the station
is a client of that hub and talks to the server at 10.47.0.1 (owner, 2026-12-08: ZeroTier removed). Setting up a
new account happens before the station switches to it, so the password typed in the wizard is used at once and
never stored.
"""

from __future__ import annotations

import secrets
import threading
import time
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import app_paths
import gui_offload
import job_faults
import cloud_groups
import group_in_air
import who_flies
from group_client import WireGuardJoin, http_json, no_wireguard_text
from group_server import FLIGHT_HOLD, MIN_PASSWORD, NOT_CLEARED, PORT, WIREGUARD, GroupServerState, start_http, wg_node
from group_sync import ASK, GONE, MINE, GroupSync, RemovedCameras
from plain_names import plain_texts
from qml_safe import plain
from settings_sync import GROUP, PERSONAL, FileSet

WG_TIMEOUT_S = 45  # the hub applies a key through its SYSTEM task (up to ~30 s)
WG_PING_EVERY_MS = 15000  # a WireGuard group: is the hub (the group server) answering?
# This station has just started: the members' stations say who flies every 5 s (_sync_timer), on a bad link later. As
# long as a flight holds (FLIGHT_HOLD), «nobody flies» is not said. While this PC's server is not open nobody can say
# it at all: not known either, but not for ever.
FLIGHTS_HEARD_S = FLIGHT_HOLD
SECOND_PRESS_S = 60
SERVER_LATE_S = 300
# Every station tells who flies at each sync (5 s): after a start «nobody has said yet» holds this long, no longer.
WHO_FLIES_WAIT_S = 12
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
RETRY_S = (15, 30, 60, 120, 240, 300)  # the waits between the station's own tries of a join nobody answered
FLIGHTS_LATE_S = 15  # a list of who flies may come this much later than the server's lock lasts (a bad link)
KEYS_AGAIN_MS = 5000  # the group's keys could not be read from Credential Manager: read again after this
AGAIN = ('offline', 'busy')  # a join that ended so is asked again by itself
RETRY_NOTE = 'Станція спробує ще раз сама.'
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
    _moved = Signal(str, object)
    _probed = Signal(object)
    _pinged = Signal(int)
    # ('current' / 'all' / 'other:<server id>', why not or ''): the cloud's and the hub's work for leaving is done
    _left = Signal(str, str)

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
        self._flights_at = -1e9  # (monotonic) when the group's server told that
        self._flying = ''
        self._flight = ('', 0.0)  # of that flight: its mark in the words to the group's server, when it began
        self._ends = {}  # camera -> (mark, begun, left): flights left whose end the server has not confirmed yet
        # (camera, begun) -> is that flight known to be over? main: armed_memory. Not known = the drone may still fly.
        self.flight_over = lambda camera, since: False
        # camera -> does this station hold its controls, by its agent: True, False = it only looks, None = not known.
        self.holds_controls = lambda camera: None
        self._held = None  # ... as last said to the group
        self._sync_busy = False
        self._name_sent = None  # the station name the group last took (None: not sent in this run)
        self._my_node = ''
        self._restart_pending = False
        self._clock = time.monotonic
        self._listening_from = self._clock()
        self._probe = probe or reachable
        self._ping = round_trip_ms
        self._ping_ms = -1
        self._pinging = False
        self._pinged.connect(self._on_pinged)
        self._server_states = {}
        self._probing = False
        self._probed.connect(self._on_probed)
        self._leaving = False
        self._leave_error = ''
        self._left.connect(self._on_left)
        self._let_go_done = None  # let_go: what follows when the hub is clear
        self._not_cleared = set()  # groups (their file) whose stations the hub did not let go: said already
        self._said_not_in = {}  # (button, cloud group) -> when «this PC is not in the group» was said
        self.wireguard_hub = None  # wireguard_hub.WireGuardHub, set by main: the group's network
        self.ask_camera = None  # main: address -> does another station fly the camera there (group_in_air.ask_camera)
        # The group in the cloud (cloud_groups.CloudGroup, set by main; plan step 3): membership, roles and the code
        # live there; this PC's hub follows it.
        self.cloud = None
        self.cloud_cameras = None  # cloud_cameras.CloudCameras, set by main: this account's cameras in that group
        self._adders = {}  # camera id -> (the station that added it, its pilot's call sign), as the server last said
        self._cloud_making = False
        self._moving = False
        self._moved.connect(self._on_moved)
        self._cloud_again = self._one_shot(60_000, self._cloud_retry)
        self._wg_fails = 0
        self._wg_timer = QTimer(self)
        self._wg_timer.setInterval(WG_PING_EVERY_MS)
        self._wg_timer.timeout.connect(self._wg_check)
        # One-shot timers are the runtime's own children (never QTimer.singleShot with a callable): they die with it, so
        # nothing is left queued for an object that is gone (a crash at the next event loop on Linux, 2026-12-07).
        self._wg_soon = self._one_shot(0, self._update_wg_timer)
        self._wg_first = self._one_shot(2000, self._wg_check)
        self._sync_soon = self._one_shot(0, self.syncNow)
        self._keys_again = self._one_shot(KEYS_AGAIN_MS, self.start)
        self._report.connect(self._on_report)
        self._created.connect(self._on_created)
        self._joined.connect(self._on_joined)
        self._synced.connect(self._on_synced)
        self._sync_worker = gui_offload.Worker('group-sync')
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._tick)
        # A join that found nobody there (the owner's station is off, no internet): tried again by itself, each miss
        # after a longer wait (audit 2.1.48, A2). Never for a refusal: a wrong or old code stays «failed».
        self._retry_timer = QTimer(self)
        self._retry_timer.setSingleShot(True)
        self._retry_timer.timeout.connect(self._retry_join)
        self._retry_step = 0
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
        """Leaving a server: the cloud's and the hub's work is under way (the station restarts when it is done)."""
        return self._leaving

    @Property(str, notify=changed)
    def leaveError(self):
        """Why the last «Вийти» / «Видалити» changed nothing; '' otherwise."""
        return self._leave_error

    def _in_air(self):
        """In flight, or home with a drone known to be armed: its link and this station stay as they are."""
        return bool(self._flying or self._account.inFlight or self._account.droneArmed())

    def _silent(self) -> str:
        """In the air only by what was last heard of a drone that is silent now: what to do (armed_memory), else ''."""
        return '' if self._flying or self._account.inFlight else self._account.droneSilent()

    def _say_silent(self) -> bool:
        """Not done because of such a drone: said (leaveError) with the ways out, True; any other flight: False."""
        text = '' if self._leaving else self._silent()
        if not text:
            return False
        self._leave_error = text + '.'
        self.changed.emit()
        return True

    def others_fly(self) -> str:
        """Who else of this PC's own group flies now: the link of their drone goes over this hub, so its tunnel is not
        built anew (audit 2026-12-31, U1). '' = nobody, '?' = not known yet, right after the start. Any thread."""
        if self._account.mode != 'owner':
            return ''
        names = self._state.others_flying()
        if names or not self._state.has_stations():
            return names
        wait = SERVER_LATE_S if self._serve and self._server is None else FLIGHTS_HEARD_S
        return '?' if self._clock() - self._listening_from < wait else ''

    def why_others(self) -> str:
        """others_fly, and the sentence about a pilot last heard flying who is silent now: a restart of this station, a
        change of account or server waits for him too (not the hub's own repair, which may be what brings him back)."""
        return self.others_fly() or self._silent_text()

    def _silent_text(self, **who) -> str:
        lost = self._state.silent_flights(**who) if self._account.mode == 'owner' else {}
        return next((group_in_air.silent_text(*one) for one in lost.values()), '')

    def _others_text(self, **who) -> str:
        """Why nothing is taken off this PC's hub: somebody else of its own group flies, or may fly. Any thread."""
        if self._account.mode != 'owner':
            return ''
        names = self._state.flying_names(**who)
        if names:
            return group_in_air.flies_text(names)
        if self.others_fly() == '?':
            return 'Ще не відомо, чи хтось із групи летить через цей ПК. Спробуйте за хвилину.'
        return self._silent_text(**who)

    def _others_fly(self, **who) -> bool:
        self._leave_error = self._others_text(**who)
        if self._leave_error:
            self.changed.emit()
        return bool(self._leave_error)

    def _on_a_server(self):
        return any(s.get('id') == self._account.activeId for s in self._account.servers)

    def _began(self, members=True) -> str:
        """Looked at again right before a step that cannot be undone: the questions before it take up to minutes. What
        flies now: this pilot, or (members) a station over this hub; '' = nothing."""
        if self._in_air():
            return 'silent' if self._silent() else 'flight'
        # Said also after the cloud's part, so not «нічого не змінено».
        return self._others_text().replace(group_in_air.NOTHING, '') if members else ''

    def _leave_in_worker(self, what, work, cloud=lambda: '', ask=lambda: '', members=True):
        """ask: who flies, when that takes a while. cloud: the cloud's part, before this PC's. Without its «done» nothing
        is left on this PC either: the group would lose its network, or go on with an owner who does not see it
        (2026-12-22). members: this PC's own hub goes too."""
        self._leaving, self._leave_error = True, ''
        self.changed.emit()

        def job():
            error = 'failed'  # a question or the cloud's part broke off: nothing is done here
            try:
                # It may begin meanwhile: this PC's network and list wait until the pilot asks again.
                error = ask() or self._began(members) or cloud() or self._began(members)
                if not error:
                    error = work() or ''
            except Exception:  # noqa: BLE001 - in work(): the account still changes, the group is left on this PC
                pass
            finally:
                self._left.emit(what, error)

        self._work(job)

    def _on_left(self, what, error):
        self._leaving = False
        if error:
            self._leave_error = self._sentence(error)
            if self.cloud is not None:
                self.cloud.refresh()  # whose the group is may be the reason
        elif what == 'person':
            self._leave_error = self._let_go_done()
        elif what.startswith('other:'):
            if not self._account.remove_other(what[len('other:') :]):
                self._leave_error = 'Не вдалося прибрати сервер. Спробуйте ще раз.'
        elif not (self._account.leaveCurrent() if what == 'current' else self._account.leave_all()):
            self._leave_error = 'Не вдалося вийти з групи. Спробуйте ще раз.'
        self.changed.emit()

    def _sentence(self, error) -> str:
        named = self._silent() if error == 'silent' else ''
        whole = str(error).endswith('.')  # a sentence already (group_in_air)
        return named + '.' if named else error if whole else cloud_groups.leave_text(error)

    def _saved(self, server_id):
        """(a server of this station, its cloud group or '')."""
        server_id = server_id or self._account.activeId
        s = next((x for x in self._account.all_servers() if x.get('id') == server_id), {})
        gid = str((s.get('server') or {}).get('cloudGroup') or '') if s.get('mode') in ('owner', 'member') else ''
        return s, gid if self.cloud is not None and self.cloud.available else ''

    @Slot(str, result='QVariantMap')
    def leaveInfo(self, server_id):
        """What leaving this server ('' = the current one) does, for the question (cloud_groups.leave_view)."""
        s, gid = self._saved(server_id)
        return cloud_groups.leave_view(s.get('mode', 'local'), *(self.cloud.known(gid) if gid else ()))

    @Property('QVariantMap', notify=changed)
    def leaveView(self):
        return self.leaveInfo('')

    @Slot(str)
    def askLeave(self, server_id):
        """The question is opened: the cloud is asked whose the group is now, and the question follows its answer."""
        gid = self._saved(server_id)[1]
        if self._leave_error:
            self._leave_error = ''
            self.changed.emit()
        if gid:
            self.cloud.look_at(gid)

    @Slot(result=bool)
    def leaveServer(self):
        """The current server is left, or deleted when that is what ``leaveView`` says; then the station restarts on
        another one. True: started (``leaving``, then ``leaveError`` when nothing changed)."""
        return self._leave_current(self.leaveView['action'])

    @Slot(result=bool)
    def deleteGroupForAll(self):
        """«Видалити групу для всіх»: its owner's own choice instead of leaving it."""
        return self._leave_current('delete' if self.leaveView['everyone'] else '')

    def _leave_current(self, action):
        if self._in_air():
            return self._say_silent()
        if self._leaving or not self._on_a_server() or not action:
            return False
        if self._others_fly():
            return True  # said (leaveError)
        gid = self._saved('')[1]
        hub = self.wireguard_hub if self._account.mode == 'member' else None
        state = self._state if self._account.mode == 'owner' else None

        path = self._path_for(self._account.activeId)

        def work() -> str:
            if hub is not None:
                hub.leave_group_tunnel()
            # The server stops after its stations are off the hub: who cannot be taken off still says here that he flies.
            why = self._clear_group(path, state, flies=self.flies_now) if state is not None else ''
            if why:
                return why
            server, self._server = self._server, None
            if server is not None:
                server.shutdown()
            return ''

        self._leave_in_worker('current', work, *([self.cloud.leave_job(gid, action)] if gid else []))
        return True

    @Slot(str, result=bool)
    def removeServer(self, server_id):
        """A saved server goes from the list without moving to it (owner, 2026-12-06, «А»): what ``leaveInfo`` said, in
        the cloud first, then here (a group's server on this PC: its member stations off the hub; the hub's lobby
        belongs to the active group and stays). Before that it is asked who flies in it (group_in_air). True: started
        or done, as in ``leaveServer``."""
        if self._in_air():
            return self._say_silent()
        if self._leaving:
            return False
        s, gid = self._saved(server_id)
        if not server_id or server_id == self._account.activeId or not s:
            return False
        own = s.get('mode') == 'owner'
        action = self.leaveInfo(server_id)['action'] if gid else ''
        if gid and not action:
            return False
        if not gid and not own:
            return self._account.remove_other(server_id)
        leave = self.cloud.leave_job(gid, action) if gid else lambda: ''
        path, states, pressed = self._path_for(server_id), [], self._clock()

        def ask():
            if own:
                states.append(GroupServerState(path, vault=self._vault))  # files and the key store: not on the screen's
            # a member who leaves takes nobody's place: the group's server waits by itself
            if not own and action != 'delete':
                return ''
            return self._other_group_flies(states[0] if own else None, gid, s.get('name'), 'one', pressed)

        def work() -> str:
            return next(filter(None, (self._clear_group(path, state, lobby=False) for state in states)), '')

        self._leave_in_worker('other:' + server_id, work, leave, ask, members=False)
        return True

    def _other_group_flies(self, state, gid, title='', button='', pressed=0.0, cloud_must=True) -> str:
        """Why a group this station is not on may not go now ('' = nobody flies in it). Blocking: a worker thread.
        button, pressed: ``_second_press``. cloud_must=False: the cloud may be silent, the group stays in it."""
        hub = self.wireguard_hub
        # While this PC is a member of another group its own hub is down: nobody flies over it, and its addresses are
        # other cameras'.
        mine = hub is not None and not hub.member_now()
        group, now, unread = self.cloud.read_now(gid) if gid else (None, None, '')
        where, unread = hub.address_of if mine else None, unread if cloud_must else ''
        why = group_in_air.why_not(state, group, where, self.ask_camera, now, unread, title)
        return self._second_press(why, title, (button, gid), pressed)

    def _second_press(self, why, title, key, pressed) -> str:
        """The cloud will never tell this PC who flies in a group it is not in: said once, and the same button pressed again
        within SECOND_PRESS_S goes on. No other refusal is passed by pressing again."""
        if why != group_in_air.not_in_text(title):
            return why
        said = self._said_not_in.get(key)
        if said is not None and 0 <= pressed - said <= SECOND_PRESS_S:
            return ''
        self._said_not_in[key] = self._clock()
        return why

    def account_flies(self) -> str:
        """Before «Видалити акаунт назавжди», right at the step: why not now, '' = nobody flies in any of its groups. Also
        in those this PC is only a member of, or not in at all: with the account the group, or the server on its other PC,
        goes. Blocking: a worker thread."""
        pressed = self._clock()
        why = self.other_groups_fly('account')
        if not why and self.cloud is not None and self.cloud.available:
            # Asked already, or the one whose server runs here: its own word is the newest (_began).
            asked = [self._saved(s['id'])[1] for s in list(self._account.servers) if s['mode'] == 'owner']
            groups = self.cloud.own_now(asked)
            if groups is None:
                return group_in_air.UNREAD
            for gid, group, now, unread in groups:
                name = group.get('name')
                why = group_in_air.why_not(group=group, now=now, unread=unread, title=name)
                why = self._second_press(why, name, ('account', gid), pressed)
                if why:
                    break
        return why or self.flies_now()

    def flies_now(self) -> str:
        """``_began`` as a sentence, for the account's own steps (cloud_runtime)."""
        began = self._began()
        return self._sentence(began) if began else ''

    def other_groups_fly(self, button='all', cloud_must=True) -> str:
        """... the same for every own group of this account that the station is not on: before all of them go."""
        pressed = self._clock()
        for s in list(self._account.servers):
            if s['mode'] == 'owner' and s['id'] != self._account.activeId:
                state = GroupServerState(self._path_for(s['id']), vault=self._vault)
                gid = self._saved(s['id'])[1]
                why = self._other_group_flies(state, gid, s.get('name'), button, pressed, cloud_must)
                if why:
                    return why
        return ''

    @Slot(result=bool)
    def leaveAllServers(self):
        """Leave every server of the account (the account stays); an own server stops and its group goes away."""
        if self._in_air():
            return self._say_silent()
        if self._leaving or not self._account.servers:
            return False
        if self._others_fly():
            return True
        self._leave_in_worker('all', self.leave_all_job(), ask=self.other_groups_fly)
        return True

    def let_go(self, done) -> str:
        """The current account goes from this PC only (``done``: account.remove_now): first its groups' stations come off
        this hub, or they would stay there with nobody left to take them off (review of PR 1098). Who flies is asked as
        ever, but the cloud's silence holds nothing: after «Видалити акаунт назавжди» it never answers again. '' = started
        (``leaving``, then ``leaveError``), else why not."""
        if self._leaving:
            return 'Зачекайте: станція вже виходить із групи.'
        if self._others_fly():
            return self._leave_error
        self._let_go_done = done
        self._leave_in_worker('person', self.leave_all_job(), ask=lambda: self.other_groups_fly('person', False))
        return ''

    def leave_all_job(self):
        """What leaving every group means on this PC, as one job for a worker thread (it waits for the hub): the own
        groups come off the hub, the server stops, the member's tunnel is left. Also «Видалити акаунт назавжди». The
        job's answer: '' = done, else why not (the account stays; pressed again it goes on)."""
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

        def work() -> str:
            # The group this station works in goes last, its server and the tunnel after it: who stops here (a flight that
            # began meanwhile, each group takes up to a minute) keeps them as they were.
            for state, path, active in sorted(owned, key=lambda group: group[2]):
                why = self._clear_group(path, state, lobby=active, flies=self.flies_now)
                if why:
                    return why
            why = self.flies_now() if leave_tunnel else ''
            if why:
                return why
            server, self._server = self._server, None
            if server is not None:
                server.shutdown()
            if leave_tunnel:
                hub.leave_group_tunnel()
            return ''

        return work

    def _clear_group(self, path, state=None, **how) -> str:
        """An own group's stations off this PC's hub (GroupServerState.delete_group): '' = done, else why not. Blocking: a
        worker thread. A hub that fails is said once, with everything as it was; pressed again, they leave its list for
        good, so a hub that fails again keeps nobody in the group for ever."""
        again = path in self._not_cleared
        try:
            state = state or GroupServerState(path, vault=self._vault)
            why = state.delete_group(**how, **({'last': True} if again else {})) or ''
        except Exception:  # noqa: BLE001 - its stations may still be on the hub: not silently
            why = NOT_CLEARED
        if why != NOT_CLEARED:
            return why
        self._not_cleared.add(path)
        return '' if again else why

    def _path_for(self, account_id):
        if self._state_path is not None and account_id == self._account.activeId:
            return self._state_path
        # Beside the registry this runtime works with, never always the station's own folder: every test run left stray
        # account folders in the owner's real data (2026-12-24).
        registry = getattr(self._account, '_path', None)
        base = Path(registry).parent if registry else None
        return app_paths.account_data(account_id, base) / 'group-server.json'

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

    def _cloud_follow(self):
        """The cloud group of the active server (its id in the server entry «cloudGroup»): the hub station follows it;
        a hub station whose group has no cloud group yet makes one by itself (maximum automation)."""
        cloud = self.cloud
        if cloud is None:
            return
        mode, server = self._account.mode, self._account.server_info()
        gid = str(server.get('cloudGroup') or '') if mode in ('owner', 'member') else ''
        hub = (self._state, self.wireguard_hub) if mode == 'owner' and self._state.ready else None
        if mode == 'member' and server.get('status') != 'approved':
            gid = ''  # a station still joining asks through its CloudJoin
        cloud.this_station = self._this_station
        cloud.proof = lambda: getattr(self.wireguard_hub, 'direct_proof', lambda: '')()
        cloud.link(gid, hub)
        if mode == 'owner' and self._state.ready and not gid and cloud.available and not self._cloud_making:
            self._cloud_create()

    def _this_station(self) -> dict:
        """This PC's station as its cloud group knows it (a worker thread reads the key); {} without WireGuard."""
        hub = self.wireguard_hub
        key = hub.own_key() if hub is not None else ''
        if not key:
            return {}
        out = {'node': wg_node(key), 'wgKey': key, 'name': self._account.stationName[:40]}
        # what a direct tunnel needs of this PC: said only when all of it is there (cloud_groups._say_station)
        box = getattr(hub, 'direct_box', lambda: '')()
        ssh = ' '.join(self._pc_ssh_key().split()[:2])
        if box and ssh:
            from version import VERSION

            out.update(v=str(VERSION), ssh=ssh, meet=box)
            # the account's key: the way back into this account's OWN cameras (a PC set up anew signs in and has it)
            acc = ' '.join(self._own_ssh_key().split()[:2])
            if acc and acc != ssh:
                out['acc'] = acc
        return out

    def camera_access(self, device_id, camera_key, box) -> dict:
        """The stations a camera lets in, for camera_prepare (a worker thread)."""
        cameras = getattr(self, 'cloud_cameras', None)
        if cameras is None or not self._cloud_on():
            return {'state': 'alone'}
        return cameras.access_for(device_id, camera_key, box)

    def camera_access_sig(self, device_id) -> str:
        cameras = getattr(self, 'cloud_cameras', None)
        return cameras.access_sig(device_id) if cameras is not None and self._cloud_on() else 'alone'

    def this_node(self) -> str:
        return self._this_station().get('node', '')

    def _cloud_hub_moved(self, have):
        """The server's addresses as the group's cloud has them now (the server says them there at every move): the
        ones this station was never told are learned, so a server that moved while this station was off is found
        (audit 2.1.48). The tunnel is pointed at one at once only while the server was not heard yet (the program
        just started), on the ground; otherwise it is next in turn for the usual change after three missed checks
        (_hub_points_learned): one missed check or a flight never turns a tunnel that may be working."""
        import wireguard_hub as _wh

        told = (self.cloud.group or {}).get('hub') or {}
        if not have.get('hubKey') or told.get('key') != have.get('hubKey'):
            return
        fresh = [str(p) for p in told.get('endpoints') or [] if _wh.ENDPOINT.fullmatch(str(p))]
        if self._hub_points_learned(have, fresh, self._ping_ms == -1):
            self._wg_fails = 0
            self.wireguard_hub.checkReach()

    def _cloud_place(self):
        """The group's server put this station on its network anew, at another address: the tunnel follows, on the
        ground only."""
        hub, server = self.wireguard_hub, self._account.server_info()
        have = dict(server.get('wg') or {})
        if self._account.mode != 'member' or server.get('status') != 'approved' or not have or hub is None:
            return
        self._cloud_hub_moved(have)
        have = dict(self._account.server_info().get('wg') or {})
        if self._in_air() or getattr(self._devices, 'activeId', '') or self._moving:
            return
        account_id, group = self._account.activeId, self.cloud.group
        stations = [s for m in group.get('members') or [] for s in m.get('stations') or []]
        # the tunnel was taken down when the owner took this PC's access (_cloud_removed), and he gave it back: the
        # group names this station again, so the tunnel comes back by itself
        down = not getattr(hub, 'member_now', lambda: True)() and bool(cloud_groups.member_wg(group, self.this_node()))
        if not down and not any(s.get('wgAddress') not in ('', None, have.get('address')) for s in stations):
            return
        self._moving = True

        def work():
            wg = cloud_groups.member_wg(group, self.this_node())
            moved = {}
            if wg and wg['hubKey'] == have.get('hubKey') and (down or wg['address'] != have.get('address')):
                moved = dict(have, address=wg['address'])
                moved = moved if hub.connect_group(moved) else {}
            self._moved.emit(account_id, moved)

        self._work(work)

    def _on_moved(self, account_id, wg):
        self._moving = False
        if wg:
            self._account.update_server_for(account_id, wg=wg)

    def _cloud_create(self):
        cloud, account_id = self.cloud, self._account.activeId
        entry = self._account.entry(account_id)
        self._cloud_making = True

        def done(gid, error):
            if gid:
                self._account.update_server_for(account_id, cloudGroup=gid)
                self._cloud_follow()
            else:
                # Offline or signed out: made at the next change of the account (and at the next start).
                self._cloud_again.start()
            self.changed.emit()

        cloud.create(
            self._state.data.get('name', '') or entry.get('server', {}).get('name', ''), entry.get('callsign', ''), done
        )

    def _cloud_retry(self):
        self._cloud_making = False
        self._cloud_follow()

    def _cloud_removed(self, gid, state):
        """The cloud says this account («removed»), or this PC of it («barred»), is no longer in its group: said here,
        and on the ground the station leaves by itself. A removed person's PC does what «Вийти з сервера» does on it
        (its tunnel to the group down, the group with its cameras and their secrets off this PC, a new start); nothing
        is said to the cloud. Never in a flight or with an armed drone: asked again at every read, so it happens after
        the landing. A group that is simply gone («none») is only said."""
        if self._account.mode != 'member' or self._account.server_info().get('cloudGroup') != gid:
            return
        hub = self.wireguard_hub
        if state == 'barred':
            # this PC only: its tunnel to the group goes down and the group's list leaves its disk and screen. The
            # group stays among its servers, so the owner's «Повернути доступ» brings it back with nothing typed here
            # (_cloud_place). What the PC still holds of a camera is worth nothing: the camera took its keys away.
            if self._in_air() or self._leaving or hub is None or not getattr(hub, 'member_now', lambda: False)():
                return
            self.cloud.forget(gid)
            self._work(hub.leave_group_tunnel)
            self.changed.emit()
            return
        self._status = 'declined'
        self._message = 'Вас вилучено з групи. Доступ до її мережі закрито — натисніть «Вийти з сервера».'
        self.changed.emit()
        if state != 'removed' or self._in_air() or self._leaving or not self._on_a_server():
            return
        self._message = 'Вас вилучено з групи. Станція виходить із неї.'

        def work():
            if hub is not None:
                hub.leave_group_tunnel()

        self._leave_in_worker('current', work)

    def _account_changed(self):
        mode = self._account.mode
        self._wg_soon.start()
        if self.cloud is not None:
            if self.cloud.on_removed is None:
                self.cloud.on_removed = self._cloud_removed
                self.cloud.changed.connect(self.changed)
                self.cloud.changed.connect(self._cloud_place)
            self._cloud_follow()
        if self._sync is not None and not self._sync_timer.isActive():
            self._sync_timer.start()
        if mode == 'owner':
            if not self._state.ready and self._state.sealed.unread:
                # Credential Manager did not answer (audit 2.1.48, S18): the group is there, its keys are read again.
                self._status, self._message = 'failed', 'Windows ще не віддала ключі групи. Станція пробує ще раз.'
                self._keys_again.start()
            elif self._state.ready:
                # «Назва цієї станції» changed here: the group's list of stations shows it at once.
                if self._state.set_station_name(self._state.node_id, self._account.stationName)[0] == 200:
                    self._name_sent = self._account.stationName
                if self._status not in ('ready',):
                    self._status, self._message = 'ready', STATE_TEXT['ready']
                self._start_server()
            elif self._status not in ('creating', 'failed'):
                self._status, self._message = (
                    'failed',
                    'Сервер групи ще не створено. Натисніть «Спробувати ще».',
                )
        elif mode == 'member':
            server = self._account.server_info()
            if server.get('status') == 'approved':
                if self._status != 'approved':
                    self._status, self._message = 'approved', 'Ви в групі «' + server.get('name', '') + '»'
                if self._account.stationName != self._name_sent:  # a new station name goes to the group at once
                    self._sync_soon.start()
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
                self._status, self._message = 'failed', 'Запит ще не надіслано. Натисніть «Спробувати ще».'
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
                self._created.emit(account_id, no_wireguard_text(hub))
                return
            self._created.emit(account_id, state.create(name, owner, password))

        self.changed.emit()
        self._work(work)

    def _on_created(self, account_id, error):
        self._agree_to_setup()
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
                self._cloud_follow()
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

    def _agree_to_setup(self, shown=''):
        """«Спробувати ще» pressed under the text ``shown``: also the yes the hub may have asked for there
        (wireguard_hub.agree); '' = that attempt is over."""
        agree = getattr(self.wireguard_hub, 'agree', None)
        if agree is not None:
            agree(shown)

    @Slot(str)
    def retryCreate(self, password):
        if self._account.mode == 'owner' and not self._state.ready:
            self._agree_to_setup(self._message)
            self.setUp(self._account.activeId, password)
            if self._status != 'creating':
                self._agree_to_setup()  # it did not even start

    def _start_server(self):
        self._update_wg_timer()
        if self._serve and self._server is None:
            try:
                self._server = start_http(self._state)
                self._listening_from = self._clock()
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
        if cloud_groups.is_cloud_code(server['code']):
            if self.cloud is None or not self.cloud.available:
                self._status, self._message = 'failed', cloud_groups.TEXT['cloud off']
                self._agree_to_setup()
                self._retry_later()  # no cloud right now: asked again by itself
                self.changed.emit()
                return
            self._join = self.cloud.joiner(self.wireguard_hub)
        else:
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
            try:
                result = self._join.run(server['code'], profile, report, server.get('requestId', ''))
            except Exception as error:  # noqa: BLE001 - never left on «joining» for good (audit 2.1.48, S4)
                job_faults.note('group-join', error)
                report('failed', 'Не вдалося приєднатися до групи. Спробуйте ще раз.')
                result = {}
            self._joined.emit(account_id, result)

        self._work(work)

    def _on_report(self, account_id, state, message, request_id):
        # «place»: the account is in the group already, nobody has to agree: only this PC has no address yet
        asked = state == 'waiting'
        self._status, self._message = ('waiting' if state == 'place' else state), message
        if request_id:
            self._account.update_server_for(account_id, requestId=request_id, status='pending', asked=asked)
        self.changed.emit()

    def _on_joined(self, account_id, result):
        self._join = None
        self._agree_to_setup()
        if result.get('status') == 'approved':
            self._account.update_server_for(
                account_id,
                status='approved',
                network=WIREGUARD,
                wg=result['wg'],
                serverNode=result.get('serverNode', ''),
                name=result.get('serverName', ''),
                owner=result.get('serverOwner', ''),
                **({'cloudGroup': result['cloudGroup']} if result.get('cloudGroup') else {}),
            )
            self._update_wg_timer()
            self._cloud_follow()
        elif result.get('status') == 'declined':
            self._account.update_server_for(account_id, status='declined')
        elif result.get('error') in ERRORS:
            self._status, self._message = 'failed', ERRORS[result['error']]
        if result.get('status') in (None, 'failed') and result.get('error') not in AGAIN:
            # Final: nobody is awaited, and the request is not taken up again by itself (_sync), only by the person.
            self._account.update_server_for(account_id, requestId='', asked=False)
        if result.get('error') in AGAIN and result.get('status') != 'approved':
            self._retry_later()
        else:
            self._retry_timer.stop()
        self.changed.emit()

    def _retry_later(self):
        """Nobody answered: the same request again after RETRY_S[step] seconds, said in the message."""
        wait = RETRY_S[min(self._retry_step, len(RETRY_S) - 1)]
        self._retry_step += 1
        if RETRY_NOTE not in self._message:
            self._message = (self._message.rstrip() + ' ' + RETRY_NOTE).strip()
        self._status = 'failed'
        self._retry_timer.start(wait * 1000)

    def _retry_join(self):
        server = self._account.server_info() if self._account.mode == 'member' else {}
        if self._join is not None or not server.get('code') or server.get('status') == 'approved':
            return
        self._start_join(self._account.activeId, server, self._account.server_key())

    @Slot(str)
    def retryJoin(self, password):
        self._retry_timer.stop()
        self._retry_step = 0
        if self._account.mode == 'member' and self._join is None:
            server = self._account.server_info()
            if server.get('status') != 'approved':
                self._agree_to_setup(self._message)
                self._account.update_server(status='pending', requestId='', asked=False)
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
            removed=RemovedCameras((data_folder or app_paths.ACCOUNT_DATA) / 'removed-cameras.json'),
            flown=lambda did: bool(self.flown_by(did)),
        )
        forgotten = getattr(devices, 'deviceForgotten', None)
        if forgotten is not None:
            forgotten.connect(self.camera_deleted)
        folder = data_folder or app_paths.ACCOUNT_DATA
        personal = data_folder or app_paths.PERSONAL_DATA
        state = folder / 'settings-sync.json'
        self._files = [
            ('me', FileSet(personal, PERSONAL, state, 'me')),
            ('group', FileSet(folder, GROUP, state, 'group')),
        ]
        if not self._sync_timer.isActive():
            self._sync_timer.start()

    @Slot(str)
    def camera_deleted(self, camera_id):
        """«Видалити» on this station: the group's server is asked now, and again at every sync until it answers."""
        if self._sync is None or not self._in_group() or self._sync.removed.get(camera_id):
            return  # (a camera another station removed is known already: GroupSync.drop)
        self._sync.removed.set(camera_id, ASK)
        self._sync_soon.start()

    def flown_by(self, camera_id) -> str:
        """Who of the group flies this camera now ('' nobody known): it is never deleted under them."""
        if self._account.mode == 'owner' and self._state.ready:
            return self._state.flown_by(camera_id, but=self._state.node_id)
        return str(self._flights.get(camera_id) or '') if self._in_group() else ''

    def flying_now(self, camera_id) -> str:
        """flown_by for the camera's side readers: a list older than the server's own lock on a flight says nothing (the
        server went away meanwhile), or a station flying that camera alone would go without its dish and logs."""
        if self._account.mode != 'owner' and time.monotonic() - self._flights_at > FLIGHT_HOLD + FLIGHTS_LATE_S:
            return ''
        return self.flown_by(camera_id)

    def flown_since(self, camera_id, moment) -> str:
        """Who took the camera after ``moment`` (monotonic), when this station flew it last: told only when every lock on
        a flight given before it has ended, so a pilot it was taken from is not named."""
        told = time.monotonic() if self._account.mode == 'owner' else self._flights_at
        return self.flying_now(camera_id) if told > moment + FLIGHT_HOLD else ''

    def nobody_flies_since(self, camera_id, moment) -> bool:
        """The group has said, a whole lock on a flight after ``moment`` (monotonic), that nobody flies this camera. Not
        known (no group, its server away, this PC's own server not open or just opened) is never «nobody»."""
        if not self._in_group() or self.flyer_unknown():
            return False
        now = time.monotonic()
        if self._account.mode == 'owner':
            told = now if self._state.ready and now - self._listening_from > FLIGHT_HOLD else -1e9
        else:
            told = self._flights_at
        fresh = now - told <= FLIGHT_HOLD + FLIGHTS_LATE_S
        return fresh and told > moment + FLIGHT_HOLD and not self.flown_by(camera_id)

    def flyer_unknown(self) -> bool:
        """This station has just started and its group has not said yet who flies («not known» is not «nobody»): its
        home screen leaves the cameras alone meanwhile (camera_agent.leave_alone), at most WHO_FLIES_WAIT_S."""
        if not self._in_group() or self._clock() - self._listening_from >= WHO_FLIES_WAIT_S:
            return False
        if self._account.mode == 'owner':
            return self._state.has_stations()
        return self._flights_at < 0

    @Slot(str, result=str)
    def deleteScope(self, camera_id):
        """What «Видалити» does in this group: 'all' (for everyone), 'mine' (another pilot's camera: only here), ''."""
        if not self._in_group() or camera_id not in self._adders:
            return ''
        if self._account.mode == 'owner':
            return 'all'
        node, callsign = self._adders[camera_id]
        return 'all' if (node and node == self._my_node) or callsign == self._account.callsign else 'mine'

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

    def grouped(self) -> bool:
        """The current server is a group's, heard now or not."""
        return self._account.mode in ('owner', 'member')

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

    def _note_flight(self, active):
        """The camera open in flight now. Left is not landed: the flight's end is said only when it is known
        (_ends_due); until then the group's server keeps this station's place as of any pilot who fell silent."""
        if active != self._flying:
            if self._flying:
                self._ends[self._flying] = (*self._flight, self._clock())
            self._flight = (secrets.token_hex(8) if active else '', self._clock())
            self._ends.pop(active, None)  # flown again: the end of the flight before is not said any more
            self._flying = active
        if active:
            self.flight_over(active, self._flight[1])  # so a word that does not change is heard in this flight too

    def _ends_due(self) -> dict:
        """{camera: mark}: the flights to call ended, at every sync until the server confirms it. Who armed and left is
        asked again each time; after FLIGHT_S the server itself counts the flight no more."""
        due = {}
        for camera, (mark, began, left) in list(self._ends.items()):
            if self._clock() - left > who_flies.FLIGHT_S:
                self._ends.pop(camera)
            elif self.flight_over(camera, began):
                due[camera] = mark
        return due

    def _holds(self, camera):
        try:
            return self.holds_controls(camera) if camera else None
        except Exception:  # noqa: BLE001 - not known: as an older station
            return None

    @Slot()
    def controlsChanged(self):
        """The controls came or went: the group hears it now, not at the next round."""
        held = self._holds(self._flying)
        if held is not None and held != self._held and self._flying == getattr(self._devices, 'activeId', ''):
            self._sync_soon.start()

    @Slot()
    def syncNow(self):
        if not self._in_group() or self._sync_busy:
            return
        active = getattr(self._devices, 'activeId', '') or ''
        self._note_flight(active)
        mark, ends = self._flight[0], self._ends_due()
        holds = self._held = self._holds(active)
        changes = self._sync.changes()
        deleted = self._sync.removed.ids(ASK)
        # Disk and key store reads (flash key, settings files, SSH key) happen in the sync thread, not here:
        # on the screen's thread they froze the start for 2.7 s (bench run 2.1.38).
        if self._account.mode == 'owner':
            self._sync_busy = True
            self._sync_run(lambda: self._synced.emit(self._owner_sync(changes, ends, active, mark, deleted, holds)))
            return
        self._sync_busy = True
        hub = self.wireguard_hub
        name = self._account.stationName

        def work():
            try:
                flash_out, outgoing = self._gather_outgoing()
                own_key = self._own_ssh_key()
                proposals = self._camera_proposals()
            except Exception as error:  # noqa: BLE001 - the sync still answers (audit 2.1.48, S4)
                self._sync_fault(error)
                flash_out, outgoing, own_key, proposals = None, [], '', {}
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
                for camera_id in deleted:
                    code, body = http_json('POST', self._server_url('/v1/cameras/remove'), {'camera': camera_id})
                    self._note_removal(result, camera_id, code, body)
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
                # The group cameras' hidden passwords (one per camera, 2026-12-21): every station logs into every
                # camera; this station's cameras the server has none for yet are proposed.
                code, body = http_json('POST', self._server_url('/v1/camera-password'), {'propose': proposals})
                if code == 200 and isinstance(body, dict):
                    result['cameraPassword'] = body
                # Who may log in to the group's cameras (audit №5): this station's key in, the members' keys back.
                code, body = http_json('POST', self._server_url('/v1/ssh-keys'), {'key': own_key or ''})
                if code == 200 and isinstance(body, dict):
                    result['sshKeys'] = body.get('keys')
                flight = self._server_url('/v1/flight')
                for camera_id, ended in ends.items():
                    code, _ = http_json('POST', flight, {'cameraId': camera_id, 'active': False, 'flight': ended})
                    self._note_end(result, camera_id, ended, code)
                if active:
                    word = {'cameraId': active, 'active': True, 'flight': mark}
                    if holds is not None:
                        word['controls'] = holds  # an older server leaves it aside
                    code, body = http_json('POST', flight, word)
                    result['refused'] = body.get('flyingBy', '') if code == 409 else ''
                code, body = http_json('GET', self._server_url('/v1/cameras'))
                if code == 200:
                    result['cameras'] = body.get('cameras') or []
                    result['removed'] = body.get('removed') or []
                    result['server'] = {
                        'name': str(body.get('serverName') or '')[:40],
                        'owner': str(body.get('serverOwner') or '')[:40],
                    }
            except Exception as error:  # noqa: BLE001 - whatever happened, the result is sent: a sync that never
                # answered stayed «busy» until the station was restarted and the flight lock ran out (audit 2.1.48, S4)
                self._sync_fault(error)
            self._synced.emit(result)

        self._sync_run(work)

    @staticmethod
    def _note_end(result, camera_id, mark, code):
        """The server's answer to the end of a flight: taken, or another station has the camera. Anything else = again."""
        if code in (200, 409):
            result.setdefault('ended', {})[camera_id] = mark

    @staticmethod
    def _note_removal(result, camera_id, code, body):
        """The server's answer to a deletion; no clear answer (busy: it is flown; an older server) = asked again."""
        if code == 200:
            result.setdefault('deleted', {})[camera_id] = GONE
        elif code == 403 and (body or {}).get('error') == 'camera-owner':
            result.setdefault('deleted', {})[camera_id] = MINE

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

    @staticmethod
    def _sync_fault(error):
        """A network or file error is the sync's everyday life; anything else is told to the black box."""
        if not isinstance(error, (OSError, ValueError, KeyError)):
            job_faults.note('group-sync', error)

    def _sync_run(self, fn):
        """Every 5 s: in ONE long-lived thread (gui_offload.Worker), never on the screen's thread. The group PC's own
        sync saved the group's state (JSON + sealed keys from Credential Manager) on the screen every 5 s (audit after
        the bench run 2026-12-10)."""
        if self._run_async:
            self._sync_worker.submit(fn, gave_up=lambda: self._synced.emit(self._no_answer()))
        else:
            fn()

    def _owner_sync(self, changes, ends, active, mark='', deleted=(), holds=None):
        """The group PC talks to its own group server's state directly (no HTTP); in the sync thread."""
        try:
            flash_out, outgoing = self._gather_outgoing()
            return self._owner_sync_steps(changes, flash_out, outgoing, ends, active, mark, deleted, holds)
        except Exception as error:  # noqa: BLE001 - as the member's sync: always an answer (audit 2.1.48, S4)
            self._sync_fault(error)
            return self._no_answer()

    def _no_answer(self):
        """What a sync that got nowhere says: nothing was sent, nothing is known; the next one may run."""
        return {
            'sent': [],
            'cameras': None,
            'me': self._my_node,
            'refused': '',
            'settingsSent': [],
            'settings': {},
            'settingsPending': [],
        }

    def _owner_sync_steps(self, changes, flash_out, outgoing, ends, active, mark, deleted=(), holds=None):
        node = self._state.node_id
        result = {
            'sent': [],
            'me': node,
            'refused': '',
            'settingsSent': [],
            'settings': {},
            'settingsPending': [scope for scope, blob in outgoing if blob],
        }
        for camera_id in deleted:
            self._note_removal(result, camera_id, *self._state.remove_camera(node, camera_id))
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
        code, body = self._state.camera_password(node, propose=self._camera_proposals())
        if code == 200:
            result['cameraPassword'] = body
        code, body = self._state.ssh_keys(node, self._own_ssh_key())
        if code == 200:
            result['sshKeys'] = body.get('keys')
        for camera_id, ended in ends.items():
            self._note_end(result, camera_id, ended, self._state.flight(node, camera_id, False, ended)[0])
        if active:
            code, body = self._state.flight(node, active, True, mark, holds)
            result['refused'] = body.get('flyingBy', '') if code == 409 else ''
        result['cameras'] = self._state.cameras(self._state.node_id)
        result['removed'] = self._state.removed_cameras()
        return result

    def _on_synced(self, result):
        self._sync_busy = False
        # Names other pilots gave come in as plain words, whatever version their server is.
        if result.get('cameras') is not None:
            result['cameras'] = plain_texts(result['cameras'], ('name', 'addedBy', 'changedBy', 'flyingBy'))
        result.update({k: plain_texts(result[k]) for k in ('refused', 'server') if result.get(k)})
        if 'nameSent' in result:
            self._name_sent = result['nameSent']
        for camera_id, mark in (result.get('ended') or {}).items():
            if self._ends.get(camera_id, ('',))[0] == mark:
                del self._ends[camera_id]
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
        for camera_id, state in (result.get('deleted') or {}).items():
            if self._sync.removed.get(camera_id) == ASK:
                self._sync.removed.set(camera_id, state)
            if state == GONE and self.cloud_cameras is not None:
                self.cloud_cameras.removed_for_all(camera_id)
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
            self._adders = {
                c['id']: (str(c.get('addedNode') or ''), str(c.get('addedBy') or '')) for c in cameras if c.get('id')
            }
            me = self._my_node
            self._flights_at = time.monotonic()
            self._flights = {c['id']: c['flyingBy'] for c in cameras if c.get('flyingBy') and c.get('flyingNode') != me}
            self._sync.apply(cameras, me=me)
            self._sync.drop(result.get('removed') or [], me=me)
        if result.get('refused'):
            self._message = 'Камеру вже взяв для польоту ' + result['refused'] + '.'
        # Servers joined before the owner's name was sent learn it here.
        known = self._account.server_info()
        fresh = {k: v for k, v in (result.get('server') or {}).items() if v and known.get(k) != v}
        if fresh and self._account.mode == 'member':
            self._account.update_server(**fresh)
        if restart:
            self._restart_pending = True
        if self._restart_pending and not self._in_air():
            # Settings from another station of this pilot or group take effect after a restart.
            self._restart_pending = False
            self.restartRequested.emit()
        self.changed.emit()

    def camera_adders(self):
        """Who added which camera of the group, and this station's own node (cloud_cameras: whose camera it is)."""
        return dict(self._adders), self._my_node

    def _pc_ssh_key(self) -> str:
        """This PC's own key (never synced): the one a camera with station lists holds under this station's name."""
        key = getattr(self, 'pc_key', None)
        try:
            return key.public_line() if key is not None else ''
        except Exception:  # noqa: BLE001 - no key store: said without it
            return ''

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

    def _camera_proposals(self):
        passwords = getattr(self, 'camera_passwords', None)
        proposals = getattr(passwords, 'group_proposals', None)
        return proposals() if callable(proposals) else {}

    def rotate_camera_password(self, device_id=''):
        """A new password for this group camera («Втрачено»: only the lost camera knew its own) or, from the group's
        owner, for every group camera (device_id ''; «Вийти на всіх інших ПК»); the other stations get it at their
        next sync. Blocking: call it in a thread. True when the new one is here."""
        main = self._main_network()
        passwords = getattr(self, 'camera_passwords', None)
        if not main or passwords is None:
            return False
        device_id = str(device_id or '')
        if not device_id and self._account.mode != 'owner':
            return True  # every group camera's password is the group owner's to change
        try:
            if self._account.mode == 'owner':
                code, body = self._state.camera_password(self._state.node_id, rotate=True, camera=device_id)
            else:
                code, body = http_json(
                    'POST', self._server_url('/v1/camera-password/rotate'), {'rotate': True, 'camera': device_id}
                )
        except (OSError, ValueError, KeyError):
            return False
        if code != 200 or not isinstance(body, dict):
            return False
        passwords.set_group(main, body)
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

    def _hub_points_learned(self, have, fresh, turn) -> bool:
        """The server's addresses this station was never told (``fresh``) join the ones it knows. ``turn``: the tunnel
        is pointed at the first of them now. Otherwise they are only learned, NEXT in turn after the address in use:
        the usual change after silence (_on_pinged) tries them first. Never turned in flight or with a drone armed:
        the server may be well and the new address may not work from here. True when the tunnel is to be turned."""
        known = [str(p) for p in have.get('endpoints') or []]
        fresh = [p for p in dict.fromkeys(str(p) for p in fresh) if p not in known][:4]
        if not fresh:
            return False
        current = have.get('endpoint') if have.get('endpoint') in known else (known[0] if known else '')
        turn = bool(turn and not self._in_air() and not getattr(self._devices, 'activeId', '')) or not current
        if turn:
            wg = dict(have, endpoints=(fresh + known)[:8], endpoint=fresh[0])
        else:
            at = known.index(current) + 1
            # The known ones are never pushed out by what was only heard of. Four more than a group names (8): with all of
            # them full and silent, the address the server moved to would never be tried in this flight.
            room = max(0, 12 - len(known))
            wg = dict(have, endpoints=known[:at] + fresh[:room] + known[at:], endpoint=current)
            if not room:
                return False
        self._account.update_server(wg=wg)
        return turn

    def wireguard_hub_found(self, points) -> bool:
        """The hub's addresses as the rendezvous has them now (wireguard_hub, when the hub is silent over the tunnel):
        the ones this station was never told are dialled first, on the ground; in flight they are only learned.
        True when the tunnel is to be pointed at a new one."""
        if not self._wireguard_member():
            return False
        return self._hub_points_learned(dict(self._account.server_info().get('wg') or {}), points, True)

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

    def _cloud_on(self):
        return self.cloud is not None and bool(self.cloud.gid) and self._account.mode in ('owner', 'member')

    @Property(bool, notify=changed)
    def inCloud(self):
        """The group lives in the cloud (membership, roles, the code); False: an older group of this PC's hub."""
        return self._cloud_on()

    @Property(str, notify=changed)
    def cloudRole(self):
        """This account in the cloud group: 'owner', 'pilot' (a member) or '' (not in a cloud group)."""
        if self._cloud_on():
            return self.cloud.role or ('owner' if self._account.mode == 'owner' else '')
        return 'owner' if self._account.mode == 'owner' else ''

    @Property(bool, notify=changed)
    def canManage(self):
        """The group's owner: the code, requests, taking access away."""
        return self.cloudRole == 'owner'

    @Property('QVariantList', notify=changed)
    def accessTaken(self):
        """«Доступ забрано»: the PCs taken out of the group and where each is still let in (cloud_groups.taken_lines)."""
        return plain(self.cloud.taken()) if self._cloud_on() else []

    @Property('QVariantList', notify=changed)
    def waitingStations(self):
        """New PCs of members that wait for the owner's word."""
        return plain(self.cloud.waiting()) if self._cloud_on() else []

    @Slot(str, bool)
    def allowStation(self, node, approve):
        """The owner lets a waiting PC in (or not), or gives a PC he took off its access back."""
        if self._cloud_on():
            self.cloud.act('allow', {'node': node, 'approve': bool(approve)})

    @Property(str, notify=changed)
    def cloudMessage(self):
        # Also while the hub station's cloud group is still being made (signed out, no internet): said, not hidden.
        on = self.cloud is not None and self.cloud.available and self._account.mode in ('owner', 'member')
        return self.cloud.message if on else ''

    @Property(str, notify=changed)
    def inviteCode(self):
        if self._cloud_on():
            return str(self.cloud.group.get('code') or '')
        if self.cloud is not None and self.cloud.available and self._account.mode == 'owner':
            return ''  # the cloud group is being made: its code comes in a moment (the old one would not work)
        return self._state.invite() if self._account.mode == 'owner' else ''

    @Property('QVariantList', notify=changed)
    def requests(self):
        if self._cloud_on():
            return plain(self.cloud.requests())
        return plain(self._state.pending()) if self._account.mode == 'owner' else []

    @Property('QVariantList', notify=changed)
    def members(self):
        if self._cloud_on():
            return plain(self.cloud.stations())
        return plain(self._state.members()) if self._account.mode == 'owner' else []

    @Property('QVariantList', notify=changed)
    def pilots(self):
        if self._cloud_on():
            return plain(self.cloud.pilots())
        return plain(self._state.pilots()) if self._account.mode == 'owner' else []

    @Property('QVariantList', notify=changed)
    def cameras(self):
        """The cameras of the cloud group and whose each is (owner, admins and pilots all see them)."""
        return plain(self.cloud.cameras()) if self._cloud_on() else []

    @Property('QVariantList', notify=changed)
    def cameraNotes(self):
        """The cameras the cloud did not take into the group, and why."""
        notes = self.cloud_cameras.notes() if self._cloud_on() and self.cloud_cameras is not None else []
        added = getattr(self, 'access_notes', None)  # camera_prepare: «нова станція отримала доступ»
        return plain(list(notes) + (list(added()) if callable(added) else []))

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
        if self._cloud_on():
            self.cloud.act('decide', {'account': request_id, 'approve': True})
            return
        self._state.decide(request_id, True)
        self.changed.emit()

    @Slot(str)
    def decline(self, request_id):
        if self._cloud_on():
            self.cloud.act('decide', {'account': request_id, 'approve': False})
            return
        self._state.decide(request_id, False)
        self.changed.emit()

    @Slot(str)
    def removeMember(self, node):
        """«Забрати доступ» of one PC (the owner) or «Відключити станцію» (one's own): at once in the cloud, also while
        somebody flies; each camera takes the PC off by itself on the ground, the group's PC at its next look."""
        if self._cloud_on():
            # the owner takes another person's PC off for good (it comes back only by his «Повернути доступ»); one's
            # own PC only leaves
            own = any(s.get('nodeId') == node and s.get('own') for s in self.cloud.stations())
            self.cloud.act('unstation', {'node': node} if own else {'node': node, 'bar': True})
            return
        if not self._others_fly(node=node):
            self._state.remove(node)
        self.changed.emit()

    @Slot(str)
    def removePilot(self, email):
        if self._cloud_on():
            who = next((p['id'] for p in self.cloud.pilots() if p['email'] == email), '')
            if who:
                self.cloud.act('remove', {'account': who})
            return
        if not self._others_fly(email=email):
            self._state.remove_pilot(email)
        self.changed.emit()

    @Slot(str)
    def handOver(self, account_id):
        """The owner gives the group to another member (asked twice in the window) and becomes a member. The group's
        network stays on this PC's hub until the direct tunnels come (plan step 5)."""
        if self._cloud_on():
            self.cloud.act('owner', {'account': account_id})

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
        if self._cloud_on():
            self.cloud.act('code')
            return
        self._state.new_code()
        self.changed.emit()

    @Slot()
    def copyInviteCode(self):
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.instance() is not None and self.inviteCode:
            QGuiApplication.clipboard().setText(self.inviteCode)

    def shutdown(self):
        if self.cloud is not None:
            self.cloud.shutdown()
        self._sync_timer.stop()
        if self._in_group() and self._account.mode == 'owner':
            self._note_flight('')  # closed = left
            for camera_id, mark in self._ends_due().items():
                self._state.flight(self._state.node_id, camera_id, False, mark)
        self._timer.stop()
        if self._join is not None:
            self._join.cancelled = True
        server, self._server = self._server, None  # leaving every group may be stopping it on its worker
        if server is not None:
            server.shutdown()
