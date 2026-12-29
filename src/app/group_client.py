"""Joining a group server with its invitation code (WireGuard: the group PC is the hub).

1. Set WireGuard up on this PC and enter the hub's lobby with the key the code's secret gives.
2. Ask the server, over the lobby, to join; the owner approves or declines.
3. When approved: become a client of the hub at this station's own address.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

import invite_code
from group_server import PORT


def no_wireguard_text(hub) -> str:
    """Why this PC has no WireGuard for a group: the hub's own reason, never a guess."""
    return hub.why_not_ready() if hub is not None else 'WireGuard для груп працює лише на Windows.'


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


class WireGuardJoin:
    """Runs in a worker thread. The station sets WireGuard up on this PC (one «Так» from Windows the first time),
    enters the hub's lobby with the key the code's secret gives, asks the group server to join (with its own WireGuard
    public key), and when approved becomes a client of the hub at its own address. report(state, message[,
    request_id]) tells the UI where it is."""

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
            report('failed', no_wireguard_text(self.hub))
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
            return {'status': 'failed', 'error': 'offline'}  # nobody there right now: group_runtime tries again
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
                return {'status': 'failed', **({'error': 'offline'} if status == 0 else {})}  # 0 = it did not answer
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
