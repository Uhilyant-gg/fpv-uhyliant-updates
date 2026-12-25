"""The group in the cloud (owner 2026-12-21, plan «акаунти і групи», step 3; tools/meet_worker/group.js).

Who is in a group and with which role (власник / адмін / пілот), the invitation code «UH-XXXX-XXXX-XXXX», join requests
and their approval live in the cloud account's service, not on a PC. The group's network is still the owner's PC hub
(WireGuard, wireguard_hub): that station FOLLOWS the cloud — it puts every approved station of the group on the hub,
publishes the hub's key and addresses, and takes a removed station off the hub (the group's camera passwords then
change, group_server._rotate_cameras).

Flight-safety rule of the plan: no cloud change ever acts on a drone in the air. The hub applies a change only while
its own station is on the ground (``idle``) and never to a station that holds a camera for a flight now
(group_server.flying_nodes): that one waits until it lands. A member station told it was removed only says so. The
cloud is never needed in flight: the hub and the stations keep working from what they have.

Everything that blocks (network, key store, the hub's SYSTEM task) runs in one worker thread; nothing here logs a
session or a key.
"""

from __future__ import annotations

import hashlib
import re
import time

from PySide6.QtCore import QObject, QTimer, Signal

import cloud_api
from gui_offload import Worker
from json_store import read_json_dict, write_json_atomic
from plain_names import plain_texts

# How often a station reads its group. Every read is a request to the cloud, and the cloud's free plan counts them by
# the day (review 3, S5): a station reads often only where that takes somebody's access away sooner.
HUB_EVERY_MS = 5_000  # the hub station while another station is on its hub: a removed one is off it within seconds
CALM_EVERY_S = 60  # … with no other station at work on its hub: nobody to take off within seconds
MEMBER_EVERY_MS = 60_000  # another station of the group: what it shows; its own click is followed by a read at once
FLIGHT_EVERY_S = 60  # … while this station flies: nothing of the group is acted on then, it is only read
JOIN_POLL_S = 6
CODE_SIGNS = '23456789ABCDEFGHJKLMNPQRSTUVWXYZ'
CODE_RE = re.compile('^[%s]{12}$' % CODE_SIGNS)
ROLE_TEXT = {'owner': 'власник', 'admin': 'адмін', 'pilot': 'пілот'}
TEXT = {
    'offline': 'Немає зв’язку з хмарою: група працює з копією на цьому ПК. Зміни дійдуть, коли буде інтернет.',
    'session': 'Увійдіть у хмарний акаунт («Акаунт»): група живе в ньому.',
    'role': 'Це може лише власник групи або адмін.',
    'owner': 'Власник не може вийти: спершу передайте групу іншому учаснику або видаліть її.',
    'code': 'Код запрошення неправильний або вже не діє. Попросіть новий.',
    'full': 'Група заповнена.',
    'owned': 'Ця камера належить іншому акаунту.',
    'in group': 'Ця камера вже в іншій групі.',
    'taken': 'Ця станція вже є в групі під іншим акаунтом.',
    'barred': 'Власник групи забрав доступ у цього ПК. Повернути його може лише власник («Сервер групи»).',
    'too many': 'Забагато запитів. Зачекайте.',
    'not found': 'Групи вже немає або вас у ній немає.',
    'pc out': 'Цей ПК прибрано з групи. Щоб повернути його, введіть пароль акаунта («Акаунт»).',
    'password': 'Щоб додати цей ПК до групи, введіть пароль акаунта ще раз («Акаунт»).',
    'server': 'Сервер групи працює на ПК цієї людини, тому забрати в неї доступ не вийде. '
    'Видаліть групу і створіть нову на своєму ПК.',
    'server mine': 'Ваш ПК — сервер цієї групи: поки в ній є інші люди, вийти не можна. '
    'Видалити групу для всіх може її власник.',
    'update': 'Цей ПК ще не може працювати з групою: увімкніть тунель станції (WireGuard) або оновіть станцію.',
}


# «Вийти» / «Видалити» of a cloud group did not happen: why, and that nothing changed.
LEAVE_TEXT = {
    'offline': 'Немає зв’язку з хмарою, тому нічого не змінено. Спробуйте, коли буде інтернет.',
    'session': 'Нічого не змінено: спершу увійдіть у хмарний акаунт («Акаунт»), група живе в ньому.',
    'role': 'Нічого не змінено: у групи вже інший власник. Прочитайте запитання ще раз.',
    'flight': 'Почався політ. Після посадки натисніть ще раз.',
    'server mine': 'Нічого не змінено: ваш ПК — сервер цієї групи, без нього вона не працює. '
    'Видалити групу для всіх може її власник.',
}


def norm_code(code) -> str:
    """«UH-XXXX-XXXX-XXXX» from what was typed or pasted (case, spaces and dashes do not matter); '' when it is not one."""
    plain = re.sub('[^0-9A-Z]', '', str(code or '').upper())
    body = plain[2:] if plain.startswith('UH') and len(plain) == 14 else plain
    return 'UH-%s-%s-%s' % (body[:4], body[4:8], body[8:]) if CODE_RE.fullmatch(body) else ''


def is_cloud_code(code) -> bool:
    return bool(norm_code(code))


def text(code) -> str:
    return TEXT.get(str(code), 'Не вдалося. Спробуйте ще раз.')


def leave_text(code) -> str:
    return LEAVE_TEXT.get(str(code)) or 'Нічого не змінено. ' + text(code)


class GroupClient(cloud_api.CloudClient):
    station = None  # () -> «<node>.<this PC's mailbox secret>»: which PC of the account calls ('' = not said)

    def _as(self):
        """The header that says which PC calls: the cloud gives a group's own data, and the list for a camera, only to a
        station of the group (tools/meet_worker/group.js, ``proven``)."""
        try:
            said = str(self.station() or '') if callable(self.station) else ''
        except Exception:  # noqa: BLE001 - no key store: asked as the account alone
            said = ''
        return {'X-Uh-Station': said} if re.fullmatch(r'[0-9a-f]{10}\.[\x21-\x7e]{20,200}', said) else None

    def mine(self, session) -> list:
        return plain_texts(list(self._call('GET', '/v1/group/mine', token=session.token).get('groups') or []))

    def create(self, session, name, callsign) -> dict:
        return self._call('POST', '/v1/group/create', {'name': name, 'callsign': callsign}, session.token)

    def join(self, session, code, callsign, station=None) -> dict:
        body = {'code': code, 'callsign': callsign}
        if station:
            body['station'] = station
        return self._call('POST', '/v1/group/join', body, session.token, headers=self._as())

    def read(self, session, gid, since=-1):
        """(version, group view or None when nothing is newer). CloudError 'not found' with ``.answer['state']``."""
        answer = self._call('GET', '/v1/group/%s?since=%d' % (gid, since), token=session.token, headers=self._as())
        group = answer.get('group')
        return int(answer.get('version') or 0), plain_texts(group) if isinstance(group, dict) else None

    def act(self, session, gid, action, body=None) -> dict:
        return self._call('POST', '/v1/group/%s/%s' % (gid, action), body or {}, session.token, headers=self._as())


# --- what the hub does with the cloud's group (pure: tested without a hub) -----------------------------------------
def hub_plan(group, on_hub, flying=(), applied_gen=0):
    """What the hub station changes so its member stations are the cloud group's.

    group: the cloud's view; on_hub: {node: member} of the hub now (group_server.station_nodes); flying: the stations
    that hold a camera for a flight now. → {'add': [(node, wgKey, pilot, name)], 'remove': [node], 'wait': [node],
    'rotate': bool}: a station in flight is never removed and never gets another key (it waits), and the cameras get a
    new password when the cloud's passwordGen went up without a removal here (a member without a station on this hub
    left). A station's place belongs to its key: one whose node is not its key's is not taken, and of two members with
    the same station the one who has it on this hub keeps it."""
    from group_server import wg_node

    hub_node = str(((group or {}).get('hub') or {}).get('node') or '')
    wanted = {}
    for member in (group or {}).get('members') or []:
        pilot = {'callsign': str(member.get('callsign') or ''), 'email': str(member.get('email') or '')}
        for station in member.get('stations') or []:
            node, key = str(station.get('node') or ''), str(station.get('wgKey') or '')
            if not node or node == hub_node or wg_node(key) != node:
                continue
            if node in wanted and (on_hub.get(node) or {}).get('email') != pilot['email']:
                continue
            wanted[node] = (node, key, pilot, str(station.get('name') or ''))
    flying = set(flying or ())
    held = [n for n in sorted(wanted) if n in flying and n in on_hub and on_hub[n].get('wgKey') != wanted[n][1]]
    add = [
        wanted[n]
        for n in sorted(wanted)
        if n not in held
        and (
            n not in on_hub
            or on_hub[n].get('wgKey') != wanted[n][1]
            or not on_hub[n].get('wgAddress')
            or on_hub[n].get('callsign') != wanted[n][2]['callsign']
        )
    ]
    gone = sorted(n for n in on_hub if n not in wanted)
    remove = [n for n in gone if n not in flying]
    wait = held + [n for n in gone if n in flying]
    gen = int((group or {}).get('passwordGen') or 0)
    return {
        'add': add,
        'remove': remove,
        'wait': wait,
        'rotate': bool(gen > applied_gen and applied_gen and not remove),
    }


def account_key_name(acc) -> str:
    """The name the cloud gives an account's SSH key on that account's cameras (group.js accountName)."""
    key = ' '.join(str(acc or '').split()[:2])
    return hashlib.sha256(('uh-account-key\n' + key).encode()).hexdigest()[:10] if key else ''


def my_account_key(group) -> str:
    """The name of this account's key as the group has it now ('' none said yet)."""
    me = (group or {}).get('me')
    return next((str(m.get('an') or '') for m in (group or {}).get('members') or [] if m.get('id') == me), '')


def my_station(group, node):
    """This station in the cloud's group, or {}."""
    for member in (group or {}).get('members') or []:
        for station in member.get('stations') or []:
            if station.get('node') == node:
                return dict(station)
    return {}


def member_wg(group, node):
    """What this member station needs to be a client of the group's hub ({address, hubKey, endpoints, endpoint}), or
    None while the hub has not given it an address yet."""
    import wireguard_hub

    station = my_station(group, node)
    hub = (group or {}).get('hub') or {}
    address, key = str(station.get('wgAddress') or ''), str(hub.get('key') or '')
    endpoints = [str(e) for e in hub.get('endpoints') or [] if wireguard_hub.ENDPOINT.fullmatch(str(e))][:8]
    if not wireguard_hub.station_address(address) or not wireguard_hub.valid_key(key) or not endpoints:
        return None
    return {'address': address, 'hubKey': key, 'endpoints': endpoints, 'endpoint': endpoints[0]}


def heir(group) -> dict:
    """The member who gets the group when this account, its owner, leaves it; {} when nobody else is in it. The cloud
    decides by the same rule (group.js «heir»): an admin, else the member who is in it the longest."""
    rest = [m for m in (group or {}).get('members') or [] if m.get('id') != group.get('me')]
    rest.sort(key=lambda m: int(m.get('since') or 0))
    return next((m for m in rest if m.get('role') == 'admin'), rest[0] if rest else {})


def leave_view(mode, group=None, out='') -> dict:
    """What leaving this server does and how the question says it: {action, title, text, everyone}.

    mode: of the server on this PC ('owner': this PC is the group's server); group: the cloud's record of its group,
    None for a server without a cloud group; out: the cloud said this account is not in the group ('removed', 'none').
    action: 'leave' (the group goes on for the others), 'delete' (gone for everyone) or '' (not known yet whose the
    group is: nothing is offered). Whose the group is comes only from the cloud, never from what this PC is: a group is
    handed over, and its owner has other PCs. everyone: the text of the separate «Видалити групу для всіх», '' when
    there is no such choice."""
    if group is None:
        if mode == 'owner':
            return _view(
                'delete',
                'Видалити сервер групи',
                'Група зникне: пілоти й станції групи втратять доступ до її мережі, спільні пристрої й пресети.',
            )
        if mode == 'member':
            return _view(
                'leave',
                'Вийти з сервера',
                'Станція вийде з мережі групи. Камери й налаштування лишаються на сервері групи — повернутися можна за '
                'кодом запрошення.',
            )
        return _view(
            'delete',
            'Видалити локальний сервер',
            'Камери цього сервера зникнуть зі станції (вони збережуться окремою папкою на диску). Акаунт лишається.',
        )
    me, role = group.get('me', ''), group.get('role', '')
    hub_mine = mode == 'owner' or bool(me) and (group.get('hub') or {}).get('account') == me
    network = ''
    if hub_mine:
        where = 'цей ПК' if mode == 'owner' else 'ваш інший ПК'
        network = ' Мережа групи працює через %s і зупиниться: через інтернет її камери стануть недоступні.' % where
    if out:
        return _view('leave', 'Вийти з сервера', 'Вас уже немає в цій групі: станція лише прибере її сервер.' + network)
    if not me or role not in ROLE_TEXT:
        return _view(
            '',
            'Вийти з сервера',
            'Хмара ще не сказала, чия це група, тому вийти поки не можна. Потрібен інтернет і вхід у хмарний акаунт.',
        )
    name = '«%s»' % (group.get('name') or 'без назви')
    others = len(group.get('members') or []) - 1
    gone = (
        'Група %s зникне для всіх (крім вас, у ній пілотів: %d): вони втратять доступ до її мережі, спільних пристроїв '
        'і пресетів. Кожна камера лишиться за акаунтом свого власника.' % (name, others)
    )
    alone = 'У групі %s лише ви: вона зникне, код запрошення перестане діяти. Ваші камери лишаться за вашим акаунтом.'
    if role == 'owner' and hub_mine:
        what = gone if others else alone % name
        elsewhere = '' if mode == 'owner' else ' Її сервер на вашому іншому ПК теж прибереться.'
        return _view('delete', 'Видалити сервер групи', what + elsewhere)
    if not others:
        return _view('leave', 'Вийти з сервера', alone % name)
    if hub_mine and role != 'owner':
        # the cloud refuses it («server mine»): the group's network is this person's PC, so nothing is offered
        here = 'цьому ПК' if mode == 'owner' else 'вашому іншому ПК'
        return _view(
            '',
            'Вийти з сервера',
            'Сервер групи %s працює на %s, тому вийти з неї не можна, поки в ній є інші люди. '
            'Видалити групу для всіх може її власник — %s.' % (name, here, owner_callsign(group) or 'інший пілот'),
        )
    if role == 'owner':
        new = heir(group)
        stays = 'Група %s лишиться, її власником стане %s (%s). Інші пілоти й їхні камери лишаються в ній.' % (
            name,
            new.get('callsign') or new.get('email') or 'інший пілот',
            ROLE_TEXT.get(new.get('role'), ''),
        )
    else:
        stays = 'Група %s лишиться, її власник — %s.' % (name, owner_callsign(group) or 'інший пілот')
    own = ' Ваші камери вийдуть із групи й лишаться за вашим акаунтом. Повернутися можна за кодом запрошення.'
    return _view('leave', 'Вийти з сервера', stays + own + network, gone if role == 'owner' else '')


def _view(action, title, what, everyone='') -> dict:
    return {'action': action, 'title': title, 'text': what, 'everyone': everyone}


def owner_callsign(group) -> str:
    for member in (group or {}).get('members') or []:
        if member.get('role') == 'owner':
            return str(member.get('callsign') or '')[:40]
    return ''


class CloudJoin:
    """Joining a group by its cloud code (runs in a worker thread; the same interface as group_client.WireGuardJoin):
    the request goes to the cloud with this station's WireGuard key; the owner or an admin approves it on any of their
    stations; the hub station puts this one on the hub and the cloud tells it its address."""

    def __init__(self, hub, client, session, sleep=time.sleep, station=None):
        self.hub, self.client, self.session, self.sleep = hub, client, session, sleep
        # () -> this PC's station as it says itself to a group (its SSH key, its mailbox): GroupRuntime.this_station
        self.station = station
        self.cancelled = False

    def run(self, code, profile, report, request_id=''):
        from group_server import wg_node

        code = norm_code(code)
        if not code:
            report('failed', TEXT['code'])
            return {'status': 'failed'}
        session = self.session()
        if session is None:
            report('failed', TEXT['session'])
            return {'status': 'failed'}
        report('joining', 'Налаштовую WireGuard на цьому ПК (Windows може попросити дозвіл — натисніть «Так»)…')
        if self.hub is None or not self.hub.ensure_ready():
            report(
                'failed', 'WireGuard на цьому ПК не налаштовано. Спробуйте ще раз і погодьтеся («Так») у вікні Windows.'
            )
            return {'status': 'failed'}
        own_key = self.hub.own_key()
        node = wg_node(own_key)
        station = {'node': node, 'wgKey': own_key, 'name': str(profile.get('stationName') or '')[:40]}
        try:
            said = dict(self.station() or {}) if callable(self.station) else {}
        except Exception:  # noqa: BLE001 - no key store: said without it
            said = {}
        if said.get('node') == node and said.get('wgKey') == own_key:
            # its SSH key and mailbox: the cloud gives the group only to a PC that said them
            station.update({k: said[k] for k in ('v', 'ssh', 'meet', 'acc') if said.get(k)})
        gid = request_id
        if not gid:
            try:
                answer = self.client.join(session, code, str(profile.get('callsign') or ''), station)
            except cloud_api.CloudError as error:
                report('failed', text(error.code))
                # «offline» (no cloud right now): group_runtime asks again by itself; a refusal stays final.
                return {'status': 'failed', **({'error': 'offline'} if error.code == 'offline' else {})}
            gid = str(answer.get('id') or '')
        report('waiting', 'Запит надіслано. Чекаємо, поки власник або адмін групи погодить.', gid)
        told = False
        while not self.cancelled:
            try:
                _, group = self.client.read(session, gid)
            except cloud_api.CloudError as error:
                state = (getattr(error, 'answer', None) or {}).get('state', '')
                if state == 'declined':
                    report('declined', 'Власник групи відхилив запит.')
                    return {'status': 'declined'}
                if error.code == 'not found' and state in ('none', 'removed'):
                    report('failed', 'Група не знає цього запиту. Надішліть запит ще раз.')
                    return {'status': 'failed'}
                if error.code in ('update', 'barred') or (error.code == 'station' and state == 'other'):
                    report('failed', text(error.code if error.code != 'station' else 'update'))
                    return {'status': 'failed'}
                if error.code == 'station' and told:
                    report('failed', text('update'))  # said, and still not known: this PC has no mailbox or SSH key
                    return {'status': 'failed'}
                if error.code == 'station':
                    told = True
                    # accepted, and the cloud has not heard this PC's own word yet («new»), or the account is in the
                    # group from another PC («none»): said once, then read again
                    try:
                        self.client.act(
                            session, gid, 'station', dict(station, **({'known': True} if state == 'new' else {}))
                        )
                    except cloud_api.CloudError as refusal:
                        if refusal.code != 'offline':
                            report('failed', text(refusal.code))
                            return {'status': 'failed'}
                    else:
                        continue
                group = None  # pending, or offline: asked again
            if group is not None:
                if not my_station(group, node):
                    # A member already (this account on another PC): this station joins the same group.
                    try:
                        self.client.act(session, gid, 'station', station)
                    except cloud_api.CloudError:
                        pass
                wg = member_wg(group, node)
                if wg is not None:
                    self.hub.connect_group(wg)
                    report('approved', 'Вас прийнято до групи «' + str(group.get('name') or '') + '».')
                    return {
                        'status': 'approved',
                        'network': 'wireguard',
                        'wg': wg,
                        'serverNode': str((group.get('hub') or {}).get('node') or ''),
                        'serverName': str(group.get('name') or '')[:40],
                        'serverOwner': owner_callsign(group),
                        'cloudGroup': gid,
                    }
                report('waiting', 'Погоджено. Чекаємо, поки станція-сервер групи дасть адресу в мережі…', gid)
            self.sleep(JOIN_POLL_S)
        return {'status': 'cancelled'}


class CloudGroup(QObject):
    """The active account's group in the cloud, for GroupRuntime: its record (a copy kept on this PC, so the group is
    shown without internet), the actions of the owner and admins, and — on the hub station — following it."""

    changed = Signal()
    left = Signal()  # a station left the group (taken off, its person removed or gone): seen in what was just read
    _done = Signal(object)

    def __init__(self, url, session, cache_path, idle=lambda: True, run_async=True, client=None, clock=time.time):
        super().__init__()
        self._client = client or (GroupClient(url) if url else None)
        self._session_of, self._path, self._idle = session, cache_path, idle
        self._clock = clock
        self._run_async = run_async
        self._worker = Worker('cloud-group') if run_async else None
        self._cache = read_json_dict(cache_path) if cache_path else {}
        self._gid = ''
        self._message = ''
        self._offline = False
        self._busy = False
        self._seen = {}  # groups of servers this station is not on, read for the question about leaving them
        self._done.connect(lambda finish: finish())
        self.hub = None  # (group_server state, wireguard hub) on the hub station, set by GroupRuntime
        self.this_station = None  # GroupRuntime: () -> {node, wgKey, name} of this PC, in the worker thread
        self.proof = None  # GroupRuntime: () -> «<node>.<mailbox secret>» of this PC (GroupClient.station)
        if isinstance(self._client, GroupClient):
            self._client.station = lambda: self.proof() if callable(self.proof) else ''
        self._applied_said = (0, '')
        self._acc_said = ('', '')
        self._read_at = -1e9
        self._saw_said = (0, '')
        self.on_removed = None  # GroupRuntime: this account is no longer in the group (shown, applied on the ground)
        self._timer = QTimer(self)
        self._timer.setInterval(MEMBER_EVERY_MS)
        self._timer.timeout.connect(self._tick)

    def _tick(self):
        """The timer's read: the hub station with no other station at work on its hub reads at the calm pace."""
        hub = self.hub
        if hub is not None and time.monotonic() - self._read_at < CALM_EVERY_S - 1:
            try:
                alone = not hub[0].stations_alive()
            except Exception:  # noqa: BLE001 - not known: read
                alone = False
            if alone:
                return
        self.refresh()

    # --- what is linked / kept -----------------------------------------------------------------------------------
    @property
    def available(self) -> bool:
        return self._client is not None

    def link(self, gid, hub=None):
        """Follow this group (a cloud group id) — or nothing (''). hub: (state, wireguard hub) on the hub station."""
        gid = str(gid or '')
        self.hub = hub
        if gid != self._gid:
            self._gid = gid
            self._message = ''
            self.changed.emit()
        self._timer.setInterval(HUB_EVERY_MS if hub is not None else MEMBER_EVERY_MS)
        if gid and self.available:
            if not self._timer.isActive():
                self._timer.start()
            self.refresh()
        else:
            self._timer.stop()

    @property
    def gid(self) -> str:
        return self._gid

    @property
    def group(self) -> dict:
        entry = (self._cache.get('groups') or {}).get(self._gid) or {}
        return dict(entry.get('group') or {})

    def known(self, gid) -> tuple:
        """(the cloud's record of a group of this station, 'removed' / 'none' when this account is not in it any more):
        ({}, '') while the cloud has not said anything about it."""
        entry = (self._cache.get('groups') or {}).get(gid) if gid == self._gid else self._seen.get(gid)
        entry = entry or {}
        return dict(entry.get('group') or {}), str(entry.get('out') or '')

    def _entry(self) -> dict:
        return dict((self._cache.get('groups') or {}).get(self._gid) or {})

    def _store(self, gid, **values):
        groups = dict(self._cache.get('groups') or {})
        entry = dict(groups.get(gid) or {})
        entry.update(values)
        groups[gid] = entry
        self._cache['groups'] = groups
        if self._path:
            try:
                write_json_atomic(self._path, self._cache)
            except OSError:
                pass  # only a copy: the cloud is asked again

    def _session(self):
        try:
            return self._session_of() if self._client is not None else None
        except Exception:  # noqa: BLE001 - no key store: signed out
            return None

    # --- in the worker thread ---------------------------------------------------------------------------------
    def _background(self, job, finish):
        def work():
            try:
                outcome = job()
            except cloud_api.CloudError as error:
                outcome = error
            except Exception:  # noqa: BLE001 - said as no answer
                outcome = cloud_api.Offline()
            self._done.emit(lambda: finish(outcome))

        if self._run_async:
            self._worker.submit(work, gave_up=lambda: self._done.emit(lambda: finish(cloud_api.Offline())))
        else:
            work()

    def refresh(self):
        """Read the group (only what is newer); on the hub station follow it (on the ground only)."""
        gid = self._gid
        if not gid or self._busy or not self.available:
            return
        session = self._session()
        if session is None:
            return
        idle = bool(self._idle())
        now = time.monotonic()
        if not idle and now - self._read_at < FLIGHT_EVERY_S:
            return
        self._read_at = now
        self._busy = True
        since = int(self._entry().get('version', -1)) if self._entry().get('group') else -1
        hub = self.hub
        stations_before = self._station_nodes()
        applied = int(self._entry().get('appliedGen') or 0)
        again = self.this_station if self._cache.get('again') and idle and hub is None else None
        say = self.this_station if idle and hub is None else None
        typed = bool(self._cache.get('typed')) and idle  # the account's password was just typed on this PC

        def job():
            try:
                version, group = self._client.read(session, gid, since)
            except cloud_api.CloudError as error:
                # the cloud does not know this PC's mailbox yet (its first read after the update), or the PC is not
                # in the group: it says itself once and reads again, with nothing typed
                state = (getattr(error, 'answer', None) or {}).get('state', '')
                if error.code != 'station' or not idle or not self._first_word(session, gid, hub, state, again, typed):
                    raise
                version, group = self._client.read(session, gid, -1)
            group = group if group is not None else self.group
            if again is not None:
                version, group = self._put_back(session, gid, version, group, again())
            elif say is not None:
                version, group = self._say_station(session, gid, version, group, say())
            followed = self._follow(session, gid, group, hub, applied) if hub is not None and idle else None
            return version, group, followed

        def finish(outcome):
            self._busy = False
            if isinstance(outcome, cloud_api.CloudError):
                self._offline = outcome.code == 'offline'
                state = (getattr(outcome, 'answer', None) or {}).get('state', '')
                if outcome.code == 'not found' and state in ('removed', 'none') and gid == self._gid:
                    self._store(gid, out=state)
                    self._message = 'Вас вилучено з групи.' if state == 'removed' else TEXT['not found']
                    if self.on_removed is not None:
                        self.on_removed(gid, state)
                elif outcome.code == 'station' and state == 'none' and gid == self._gid:
                    # this PC was taken out of the group, its account is still in it: said, not silent
                    self._message = TEXT['pc out']
                self.changed.emit()
                return
            version, group, followed = outcome
            self._offline = False
            values = {'version': version, 'group': group, 'out': ''}
            self._cache.pop('typed', None)
            if again is not None:
                self._cache['again'] = False  # kept on the disk by _store
            if followed is not None:
                values['appliedGen'] = followed
            self._store(gid, **values)
            self.changed.emit()
            if gid == self._gid and (group or {}).get('members') and stations_before - self._station_nodes():
                self.left.emit()  # a station left the group: the cameras this PC reaches are told at once

        self._background(job, finish)

    def _station_nodes(self) -> set:
        """The stations of the group as this PC's copy has them (every member sees them)."""
        return {str(s.get('node')) for m in self.group.get('members') or [] for s in m.get('stations') or []}

    def _first_word(self, session, gid, hub, state, again, typed=False) -> bool:
        """This PC says which station it is (worker thread) → True when the group may be read again. «new»: it is in
        the group, the cloud has no mailbox of it yet; «none»: it is not in the group and its password was just typed
        (``signed_in``); «other»: the cloud holds another mailbox for this PC (its key store was cleared and the
        WireGuard key stayed): it says the new one right after the password was typed on it, the cloud takes it from
        nobody else. The group server's PC says it with its hub."""
        own = dict(self.this_station() if self.this_station else {})
        if not (own.get('node') and own.get('meet') and own.get('ssh')):
            return False
        try:
            if hub is not None:
                state_of, wg = hub
                fine = state in ('new', 'none') or (state == 'other' and typed)
                if not fine or wg is None or own.get('wgKey') != wg.hub_key():
                    return False  # («none»: a group just made, nobody said its server yet)
                known = list(((self.group.get('hub') or {}).get('endpoints')) or wg.endpoints() or [])[:8]
                word = {'node': state_of.node_id, 'key': wg.hub_key(), 'endpoints': known}
                word.update({k: str(own[k]) for k in ('ssh', 'meet', 'v', 'acc') if own.get(k)})
                self._client.act(session, gid, 'hub', word)
            elif state == 'new':
                if self._client.act(session, gid, 'station', dict(own, known=True)).get('pending'):
                    return False  # an account one of whose PCs the owner took off: he decides
            elif state == 'other' and typed:
                self._client.act(session, gid, 'station', dict(own, known=True))
            elif state == 'none' and again is not None:
                self._client.act(session, gid, 'station', own)
            else:
                return False
        except cloud_api.CloudError as error:
            if error.code == 'offline':
                raise
            return False
        return True

    def signed_in(self):
        """The account's password was typed on this PC: if its station had to leave the group («Вийти на всіх інших ПК»
        on another one), it comes back by itself. Only then: a station taken off by the owner stays off."""
        self._cache['again'] = bool(self._gid) and self.hub is None
        self._cache['typed'] = bool(self._gid)
        self.refresh()

    def _say_station(self, session, gid, version, group, station):
        """This PC's station tells the group what a direct tunnel needs of it (its version, SSH key, mailbox), when the
        group does not have it yet (worker thread, on the ground). A PC that is not in the group is not put into it
        here (``_put_back`` does that, only after the password was typed)."""
        mine = my_station(group, station.get('node', ''))
        said = {k: station.get(k) for k in ('v', 'ssh', 'meet') if station.get(k)}
        # the account's key is the ACCOUNT's in the group, one for all its PCs: said when the group has another one
        # (it was made anew), once: a key the cloud does not take (an older one) is not said at every read
        acc = str(station.get('acc') or '')
        keyed = bool(acc) and account_key_name(acc) != my_account_key(group) and self._acc_said != (acc, gid)
        if not mine or not said or (all(mine.get(k) == v for k, v in said.items()) and not keyed):
            return version, group
        if not keyed:
            station = {k: v for k, v in station.items() if k != 'acc'}
        self._acc_said = (acc, gid)
        try:
            # «known»: only said again, a PC that is not in the group is never put into it by this
            answer = self._client.act(session, gid, 'station', dict(station, known=True))
        except cloud_api.CloudError as error:
            if error.code == 'offline':
                raise
            return version, group
        if int(answer.get('version') or 0) <= version:
            return version, group
        return self._client.read(session, gid, -1)

    def call_now(self, action, body, gid=None):
        """One call about the group, waited for (a worker thread; camera_prepare while it holds a camera's session).
        → (error code or '', answer)."""
        gid = gid or self._gid
        session = self._session()
        if not gid or session is None:
            return 'session', {}
        try:
            return '', dict(self._client.act(session, gid, action, body) or {})
        except cloud_api.CloudError as error:
            return error.code, {}
        except Exception:  # noqa: BLE001 - said as no answer
            return 'offline', {}

    def _put_back(self, session, gid, version, group, station):
        """This PC's station in the group again when it is not there (worker thread)."""
        if not station.get('node') or not (group or {}).get('members') or my_station(group, station['node']):
            return version, group
        try:
            self._client.act(session, gid, 'station', station)
        except cloud_api.CloudError as error:
            if error.code == 'offline':
                raise  # asked again with the next read
            return version, group
        again = self._client.read(session, gid)
        return again if again[1] is not None else (version, group)

    def settled(self, groups, done):
        """Which of these groups ([{id, gen}], «Вийти на всіх інших ПК») still wait for their server to take the
        account's other stations off: done([…]) on the screen's thread. A group that is gone or has no server waits for
        nothing."""
        session = self._session()
        if session is None:
            done(groups)
            return
        if any(g['id'] == self._gid for g in groups):
            self.refresh()  # this PC may be the server itself

        def job():
            left = []
            for group in groups:
                try:
                    hub = (self._client.read(session, group['id'])[1] or {}).get('hub') or {}
                    if hub.get('node') and int(hub.get('applied') or 0) < group['gen']:
                        left.append(group)
                except cloud_api.CloudError as error:
                    if error.code != 'not found':
                        left.append(group)
            return left

        self._background(job, lambda left: done(groups if isinstance(left, cloud_api.CloudError) else left))

    def look_at(self, gid):
        """The question about leaving a group is opened: whose it is now, also of a server this station is not on."""
        if gid == self._gid:
            self.refresh()
            return
        session = self._session()
        self._seen.pop(gid, None)  # what it was at the last question is no answer now
        if not gid or session is None:
            return

        def finish(outcome):
            if not isinstance(outcome, cloud_api.CloudError):
                self._seen[gid] = {'group': outcome[1]}
            else:
                state = (getattr(outcome, 'answer', None) or {}).get('state', '')
                if outcome.code == 'not found' and state in ('removed', 'none'):
                    self._seen[gid] = {'out': state}
            self.changed.emit()

        self._background(lambda: self._client.read(session, gid), finish)

    def leave_job(self, gid, action):
        """For a worker thread: this account leaves the group, or deletes it for everyone. '' when the cloud did it (or
        the account is not in the group any more), else why not: then nothing may change on this PC either."""
        session = self._session()

        def job():
            if session is None:
                return 'session'
            try:
                self._client.act(session, gid, action, {'everyone': True} if action == 'delete' else None)
            except cloud_api.CloudError as error:
                return '' if error.code == 'not found' else error.code
            except Exception:  # noqa: BLE001 - no clear answer: not left
                return 'offline'
            return ''

        return job

    def _follow(self, session, gid, group, hub, applied_gen):
        """The hub station makes its hub the cloud group's (worker thread). → the camera password generation now
        applied."""
        state, wg = hub
        # Never from an empty answer: a group always has its owner, so no members means nothing was read.
        if not state.ready or wg is None or not (group or {}).get('members'):
            return applied_gen
        on_hub = state.station_nodes()
        plan = hub_plan(group, on_hub, state.flying_nodes(), applied_gen)
        for node, key, pilot, name in plan['add']:
            state.admit_station(node, pilot, name, key)
        for node in plan['remove']:
            state.remove(node)  # off the hub at once; every group camera gets a new password (on the ground)
        if plan['rotate']:
            state.rotate_cameras()
        addresses = {n: str(m.get('wgAddress') or '') for n, m in state.station_nodes().items()}
        hub_info = (group or {}).get('hub') or {}
        gen = int(group.get('passwordGen') or 0)
        # A station still in flight keeps the old generation «not applied»: the password changes after it lands.
        applied = applied_gen if plan['wait'] or any(n in addresses for n in plan['remove']) else gen
        body = {'node': state.node_id, 'key': wg.hub_key(), 'endpoints': list(wg.endpoints() or [])[:8]}
        # the server PC's own SSH key: a member's station writes it onto the group's cameras with the others (access);
        # its mailbox and version: the cloud tells by them that this PC knows the direct tunnels and which PC calls
        own = self.this_station() if self.this_station else {}
        ssh = ' '.join(str(own.get('ssh') or '').split()[:2])
        more = {k: str(own[k]) for k in ('meet', 'v') if own.get(k) and own.get('wgKey') == body['key']}
        acc = str(own.get('acc') or '') if own.get('wgKey') == body['key'] else ''
        keyed = bool(acc) and account_key_name(acc) != my_account_key(group) and self._acc_said != (acc, gid)
        # the generation it has SEEN (it may wait for a landing to reach it): «забере після посадки», not «не вмикався»
        saw = gen if int(hub_info.get('saw') or 0) < gen else 0
        known = {
            s.get('node'): s.get('wgAddress', '') for m in group.get('members') or [] for s in m.get('stations') or []
        }
        if (
            hub_info.get('key') != body['key']
            or hub_info.get('node') != body['node']
            or list(hub_info.get('endpoints') or []) != body['endpoints']
            or any(known.get(n, a) != a for n, a in addresses.items())
            or (ssh and hub_info.get('ssh') != ssh)
            or any(hub_info.get(k) != v for k, v in more.items())
            or keyed
            or (applied > int(hub_info.get('applied') or 0) and self._applied_said != (applied, gid))
            or (saw and self._saw_said != (saw, gid))
        ):
            said = dict(body, addresses=addresses, applied=applied, **({'ssh': ssh} if ssh else {}), **more)
            if keyed:
                said['acc'] = acc
                self._acc_said = (acc, gid)
            if saw:
                said['saw'] = saw
            self._client.act(session, gid, 'hub', said)
            self._applied_said = (applied, gid)  # once: a cloud before 2.1.49 does not keep it
            self._saw_said = (saw, gid)
        return applied

    # --- what GroupRuntime shows ------------------------------------------------------------------------------
    @property
    def role(self) -> str:
        return str(self.group.get('role') or '') if self._gid else ''

    @property
    def manager(self) -> bool:
        return self.role in ('owner', 'admin')

    @property
    def message(self) -> str:
        return self._message or (TEXT['offline'] if self._offline and self._gid else '')

    def requests(self):
        return [
            {
                'requestId': str(r.get('id') or ''),
                'callsign': str(r.get('callsign') or ''),
                'email': str(r.get('email') or ''),
                'stationName': str((r.get('station') or {}).get('name') or ''),
            }
            for r in self.group.get('requests') or []
        ]

    def pilots(self):
        group = self.group
        me, role = group.get('me', ''), group.get('role', '')
        hub = group.get('hub') or {}
        rows = []
        for m in sorted(
            group.get('members') or [],
            key=lambda m: (('owner', 'admin', 'pilot').index(m.get('role', 'pilot')), m.get('callsign', '')),
        ):
            mine = m.get('id') == me
            nodes = {s.get('node', '') for s in m.get('stations') or []}
            if hub.get('node') and hub.get('account') == m.get('id'):
                nodes.add(hub['node'])  # the server station is in the group too («станцій: 0», bench 2.1.46)
            rows.append(
                {
                    'id': m.get('id', ''),
                    'callsign': m.get('callsign', ''),
                    'email': m.get('email', ''),
                    'role': m.get('role', ''),
                    'roleText': ROLE_TEXT.get(m.get('role', ''), ''),
                    'owner': m.get('role') == 'owner',
                    'me': mine,
                    'stations': len(nodes),
                    'removable': not mine
                    and m.get('role') != 'owner'
                    and (role == 'owner' or (role == 'admin' and m.get('role') == 'pilot')),
                    'canRole': role == 'owner' and not mine and m.get('role') != 'owner',
                    'canHandOver': role == 'owner' and not mine,
                }
            )
        return rows

    def stations(self):
        group = self.group
        me, role = group.get('me', ''), group.get('role', '')
        hub = group.get('hub') or {}
        rows = []
        for m in group.get('members') or []:
            for s in m.get('stations') or []:
                rows.append(
                    {
                        'nodeId': s.get('node', ''),
                        'stationName': s.get('name', ''),
                        'callsign': m.get('callsign', ''),
                        'role': 'owner' if s.get('node') == hub.get('node') else 'pilot',
                        'removable': m.get('id') == me
                        or role == 'owner'
                        or (role == 'admin' and m.get('role') == 'pilot'),
                    }
                )
        return rows

    def cameras(self):
        """The group's cameras as the cloud lists them: the name and whose it is (every member sees them all)."""
        group = self.group
        me, members = group.get('me', ''), {m.get('id'): m for m in group.get('members') or []}
        rows = [
            {
                'id': str(c.get('id') or ''),
                'name': str(c.get('name') or ''),
                'callsign': str((members.get(c.get('owner')) or {}).get('callsign') or ''),
                'me': bool(me) and c.get('owner') == me,
            }
            for c in group.get('cameras') or []
        ]
        return sorted(rows, key=lambda r: r['name'].casefold())

    @property
    def offline(self) -> bool:
        return self._offline

    # --- actions ----------------------------------------------------------------------------------------------
    def camera_call(self, gid, action, body, done):
        """The station's own change of a camera in the group (cloud_cameras): done(error code or '', answer) on the
        screen's thread; nothing is said in the group's line."""
        session = self._session()
        if session is None:
            done('session', {})
            return

        def finish(outcome):
            failed = isinstance(outcome, cloud_api.CloudError)
            done(outcome.code if failed else '', {} if failed else outcome)

        self._background(lambda: self._client.act(session, gid, action, body), finish)

    def act(self, action, body=None, done=None, gid=None):
        """One action on the group (decide, remove, role, owner, leave, delete, code, station, unstation, me…), then
        the group read again. done(error code or ''), on the screen's thread."""
        gid = gid or self._gid
        session = self._session()
        if not gid or session is None:
            self._message = TEXT['session'] if gid else ''
            self.changed.emit()
            if done:
                done('session')
            return

        def finish(outcome):
            error = outcome.code if isinstance(outcome, cloud_api.CloudError) else ''
            self._message = text(error) if error else ''
            if action == 'code' and not error:
                group = self.group
                group['code'] = str(outcome.get('code') or '')
                self._store(gid, group=group)
            self.changed.emit()
            if done:
                done(error)
            if not error and action not in ('leave', 'delete'):
                self.refresh()

        self._background(lambda: self._client.act(session, gid, action, body), finish)

    def create(self, name, callsign, done):
        """A new group in the cloud for this hub station; done(gid or '', error code)."""
        session = self._session()
        if session is None:
            done('', 'session')
            return

        def finish(outcome):
            if isinstance(outcome, cloud_api.CloudError):
                self._message = text(outcome.code)
                self.changed.emit()
                done('', outcome.code)
                return
            gid = str(outcome.get('id') or '')
            self._store(
                gid, version=-1, group={'id': gid, 'name': name, 'role': 'owner', 'code': outcome.get('code', '')}
            )
            done(gid, '')

        self._background(lambda: self._client.create(session, name, callsign), finish)

    def joiner(self, hub):
        return CloudJoin(hub, self._client, self._session, station=self.this_station)

    def shutdown(self):
        self._timer.stop()
