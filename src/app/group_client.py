"""Joining a group server with its invitation code.

1. Enter the server's lobby network (anyone with the code may).
2. Ask the server, at its own address in the lobby, to join; the owner approves or declines.
3. When approved: join the group's main network and leave the lobby.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

import invite_code
import zerotier_local as zt
from group_server import PORT


def server_url(network_id, path):
    address = zt.rfc4193_address(network_id, network_id[:10])
    return f'http://[{address}]:{PORT}{path}'


def http_json(method, url, body=None, timeout=5):
    data = json.dumps(body).encode('utf-8') if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode('utf-8') or '{}')
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read().decode('utf-8') or '{}')
        except ValueError:
            return error.code, {}


class GroupJoin:
    """Runs in a worker thread; report(state, message) tells the UI where it is."""

    def __init__(self, local, http=http_json, sleep=time.sleep, clock=time.monotonic):
        self.zt = local
        self.http = http
        self.sleep = sleep
        self.clock = clock
        self.cancelled = False

    def _wait_network(self, network, seconds):
        deadline = self.clock() + seconds
        while not self.cancelled and self.clock() < deadline:
            snap = self.zt.snapshot()
            if snap.get('networks', {}).get(network, {}).get('status') == 'OK':
                return True
            self.sleep(2)
        return False

    def run(self, code, profile, report, request_id=''):
        """Returns a result dict: {'status': approved|declined|failed|cancelled, ...}."""
        try:
            lobby, secret = invite_code.parse(code)
        except ValueError:
            report('failed', 'Код запрошення неправильний. Перевірте його.')
            return {'status': 'failed'}
        report('joining', 'Підключаюся до сервера групи…')
        if not self.zt.join(lobby):
            report('failed', 'ZeroTier не працює на цьому комп’ютері. Встановіть і запустіть ZeroTier.')
            return {'status': 'failed'}
        if not self._wait_network(lobby, 120):
            report('failed', 'Сервер групи не відповідає. Можливо, станція власника вимкнена.')
            return {'status': 'failed'}
        if not request_id:
            answer = (0, {})
            for _ in range(10):
                try:
                    answer = self.http('POST', server_url(lobby, '/v1/join'), dict(profile, secret=secret))
                    break
                except OSError:
                    self.sleep(3)
            status, body = answer
            if status == 403 and body.get('error') == 'password':
                report('failed', 'Неправильний пароль для цієї пошти.')
                return {'status': 'failed', 'error': 'password'}
            if status == 400 and body.get('error') == 'password-short':
                report('failed', 'Пароль має бути щонайменше з 8 символів.')
                return {'status': 'failed', 'error': 'password-short'}
            if status == 403:
                report('failed', 'Код запрошення застарів. Попросіть у власника новий.')
                return {'status': 'failed'}
            if status != 200:
                report('failed', 'Сервер групи не прийняв запит. Спробуйте ще раз.')
                return {'status': 'failed'}
            if body.get('status') == 'approved':
                return self._approved(lobby, body, report)
            request_id = body.get('requestId', '')
        report('waiting', 'Запит надіслано. Чекаємо, поки власник сервера погодить.', request_id)
        while not self.cancelled:
            try:
                status, body = self.http('GET', server_url(lobby, '/v1/join/' + request_id))
            except OSError:
                status, body = 0, {}
            if status == 200 and body.get('status') == 'approved':
                return self._approved(lobby, body, report)
            if status == 200 and body.get('status') == 'declined':
                report('declined', 'Власник сервера відхилив запит.')
                self.zt.leave(lobby)
                return {'status': 'declined'}
            if status == 404:
                report('failed', 'Сервер не знає цього запиту. Надішліть запит ще раз.')
                return {'status': 'failed'}
            self.sleep(5)
        return {'status': 'cancelled'}

    def _approved(self, lobby, body, report):
        main = zt.validate_network_id(body.get('mainNetwork'))
        self.zt.join(main)
        self.zt.leave(lobby)
        report('approved', 'Вас прийнято до групи «' + str(body.get('serverName') or '') + '».')
        return {
            'status': 'approved',
            'mainNetwork': main,
            'serverNode': lobby[:10],
            'serverName': str(body.get('serverName') or ''),
            'serverOwner': str(body.get('serverOwner') or '')[:40],
        }


class WireGuardJoin:
    """Joining a WireGuard group (owner, 2026-12-07): no ZeroTier. The station sets WireGuard up on this PC (one
    «Так» from Windows the first time), enters the hub's lobby with the key the code's secret gives, asks the group
    server to join (with its own WireGuard public key), and when approved becomes a client of the hub at its own
    address. report(state, message[, request_id]) as GroupJoin's."""

    HELLO_TRIES = 8  # about 16 s per address of the hub: the tunnel's first handshake

    def __init__(self, hub, http=http_json, sleep=time.sleep, clock=time.monotonic):
        self.hub = hub
        self.http = http
        self.sleep = sleep
        self.clock = clock
        self.cancelled = False

    @staticmethod
    def url(path):
        import wireguard_hub

        return f'http://{wireguard_hub.HUB_IP}:{PORT}{path}'

    def _answers(self):
        for _ in range(self.HELLO_TRIES):
            if self.cancelled:
                return False
            try:
                status, _ = self.http('GET', self.url('/v1/hello'), timeout=3)
                if status == 200:
                    return True
            except OSError:
                pass
            self.sleep(2)
        return False

    def _lobby(self, info):
        """The hub reached through its lobby: the endpoint that answered, or ''."""
        private, _ = invite_code.lobby_keys(info['secret'])
        for endpoint in info['endpoints']:
            if self.cancelled:
                return ''
            if self.hub.enter_lobby(private, info['hubKey'], endpoint) and self._answers():
                return endpoint
        return ''

    def run(self, code, profile, report, request_id=''):
        try:
            info = invite_code.parse_wireguard(code)
        except ValueError:
            report('failed', 'Код запрошення неправильний. Перевірте його.')
            return {'status': 'failed'}
        report('joining', 'Налаштовую WireGuard на цьому ПК (Windows може попросити дозвіл — натисніть «Так»)…')
        if self.hub is None or not self.hub.ensure_ready():
            report(
                'failed', 'WireGuard на цьому ПК не налаштовано. Спробуйте ще раз і погодьтеся («Так») у вікні Windows.'
            )
            return {'status': 'failed'}
        own_key = self.hub.own_key()
        report('joining', 'Підключаюся до сервера групи…')
        endpoint = self._lobby(info)
        if not endpoint:
            report(
                'failed',
                'Сервер групи не відповідає. Можливо, станція власника вимкнена або її адреса змінилася'
                ' (попросіть новий код).',
            )
            return {'status': 'failed'}
        if not request_id:
            answer = (0, {})
            for _ in range(5):
                try:
                    answer = self.http(
                        'POST', self.url('/v1/join'), dict(profile, secret=info['secret'], wgKey=own_key)
                    )
                    break
                except OSError:
                    self.sleep(3)
            status, body = answer
            if status == 403 and body.get('error') == 'password':
                report('failed', 'Неправильний пароль для цієї пошти.')
                return {'status': 'failed', 'error': 'password'}
            if status == 400 and body.get('error') == 'password-short':
                report('failed', 'Пароль має бути щонайменше з 8 символів.')
                return {'status': 'failed', 'error': 'password-short'}
            if status == 403:
                report('failed', 'Код запрошення застарів. Попросіть у власника новий.')
                return {'status': 'failed'}
            if status != 200:
                report('failed', 'Сервер групи не прийняв запит. Спробуйте ще раз.')
                return {'status': 'failed'}
            if body.get('status') == 'approved':
                return self._approved(body, info, endpoint, report)
            request_id = body.get('requestId', '')
        report('waiting', 'Запит надіслано. Чекаємо, поки власник сервера погодить.', request_id)
        while not self.cancelled:
            try:
                status, body = self.http('GET', self.url('/v1/join/' + request_id))
            except OSError:
                status, body = 0, {}
            if status == 200 and body.get('status') == 'approved':
                return self._approved(body, info, endpoint, report)
            if status == 200 and body.get('status') == 'declined':
                report('declined', 'Власник сервера відхилив запит.')
                self.hub.leave_group_tunnel()
                return {'status': 'declined'}
            if status == 404:
                report('failed', 'Сервер не знає цього запиту. Надішліть запит ще раз.')
                return {'status': 'failed'}
            self.sleep(5)
        return {'status': 'cancelled'}

    def _approved(self, body, info, endpoint, report):
        import wireguard_hub

        address = str(body.get('wgAddress') or '')
        hub_key = str(body.get('hubKey') or info['hubKey'])
        endpoints = [str(e) for e in body.get('endpoints') or [] if wireguard_hub.ENDPOINT.fullmatch(str(e))]
        endpoints = endpoints or info['endpoints']
        if not wireguard_hub.station_address(address) or not wireguard_hub.valid_key(hub_key):
            report('failed', 'Сервер групи не дав адреси в мережі WireGuard. Спробуйте ще раз.')
            return {'status': 'failed'}
        wg = {'address': address, 'hubKey': hub_key, 'endpoints': endpoints[:8], 'endpoint': endpoint}
        self.hub.connect_group(wg)
        report('approved', 'Вас прийнято до групи «' + str(body.get('serverName') or '') + '».')
        return {
            'status': 'approved',
            'network': 'wireguard',
            'wg': wg,
            'serverNode': str(body.get('serverNode') or ''),
            'serverName': str(body.get('serverName') or ''),
            'serverOwner': str(body.get('serverOwner') or '')[:40],
        }
