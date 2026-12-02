"""Tests of the station-side cloud account client against a local in-memory service.

The fake service speaks the wire protocol of ``docs/CLOUD_ACCOUNTS_PROTOCOL.md`` on 127.0.0.1 only
and keeps everything in plain dictionaries: it deliberately does not hash anything, because it
exists to exercise the client, not to prove the Worker. No test touches the real network.
"""

import base64
import hashlib
import json
import secrets
import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import account
import cloud_client as cc
from cloud_client import CloudClient, CloudError

EMAIL = 'pilot@example.com'
PASSWORD = 'correct-horse-1'
CODE = '123456'
TOKEN_LIFETIME = 900


class FakeCloud:
    """The in-memory state of the fake service (accounts, tokens and recovery codes)."""

    def __init__(self):
        self.accounts = {}
        self.codes = {}
        self.recover_requests = {}
        self.mail_configured = True
        self.requests = []

    def new_token(self):
        return secrets.token_hex(32)


class CloudHandler(BaseHTTPRequestHandler):
    """One request of the protocol; the state lives on the ThreadingHTTPServer."""

    protocol_version = 'HTTP/1.1'
    server_version = 'FakeCloud/1'

    def log_message(self, *args):
        pass

    @property
    def cloud(self):
        return self.server.state

    def _record(self, path):
        self.cloud.requests.append(
            {
                'method': self.command,
                'path': path,
                'contentType': self.headers.get('Content-Type'),
                'authorization': self.headers.get('Authorization'),
            }
        )

    def _body(self):
        length = int(self.headers.get('Content-Length') or 0)
        try:
            value = json.loads(self.rfile.read(length) or b'{}')
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}

    def _send(self, status, body):
        raw = json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _error(self, status, code, **extra):
        self._send(status, dict(error=code, **extra))

    def _account(self):
        token = str(self.headers.get('Authorization') or '')
        if not token.startswith('Bearer '):
            return None
        token = token[len('Bearer ') :]
        for entry in self.cloud.accounts.values():
            if token and token in entry['tokens']:
                return entry
        return None

    # -- routes ---------------------------------------------------------------------------------
    def do_POST(self):
        path = urlsplit(self.path).path
        self._record(path)
        body = self._body()
        if path == '/v1/register':
            return self._register(body)
        if path == '/v1/login':
            return self._login(body)
        if path == '/v1/logout':
            return self._logout()
        if path == '/v1/recover/request':
            return self._recover_request(body)
        if path == '/v1/recover/confirm':
            return self._recover_confirm(body)
        self._error(404, 'server-error')

    def do_GET(self):
        path = urlsplit(self.path).path
        self._record(path)
        if path != '/v1/sync':
            return self._error(404, 'server-error')
        account = self._account()
        if account is None:
            return self._error(401, 'token-invalid')
        self._send(200, {'rev': account['rev'], 'sync': account['sync']})

    def do_PUT(self):
        path = urlsplit(self.path).path
        self._record(path)
        body = self._body()
        if path != '/v1/sync':
            return self._error(404, 'server-error')
        account = self._account()
        if account is None:
            return self._error(401, 'token-invalid')
        try:
            rev = int(body.get('rev'))
        except (TypeError, ValueError):
            return self._error(400, 'server-error')
        if rev != account['rev']:
            return self._send(409, {'error': 'rev-conflict', 'rev': account['rev'], 'sync': account['sync']})
        account['rev'] += 1
        account['sync'] = body.get('sync')
        self._send(200, {'rev': account['rev']})

    # -- endpoints ------------------------------------------------------------------------------
    def _register(self, body):
        email = str(body.get('email') or '').strip()
        password = str(body.get('password') or '')
        callsign = str(body.get('callsign') or '').strip()
        if '@' not in email or email.startswith('@') or email.endswith('@'):
            return self._error(400, 'email-invalid')
        if len(password) < 8:
            return self._error(400, 'password-short')
        if not callsign:
            return self._error(400, 'callsign-invalid')
        if email.casefold() in self.cloud.accounts:
            return self._error(409, 'email-known')
        token = self.cloud.new_token()
        self.cloud.accounts[email.casefold()] = {
            'email': email,
            'callsign': callsign,
            'password': password,
            'rev': 0,
            'sync': None,
            'tokens': {token},
        }
        self._send(201, {'token': token, 'account': {'email': email, 'callsign': callsign}, 'rev': 0, 'sync': None})

    def _login(self, body):
        account = self.cloud.accounts.get(str(body.get('email') or '').strip().casefold())
        if account is None or account['password'] != str(body.get('password') or ''):
            return self._error(401, 'password-wrong')
        token = self.cloud.new_token()
        account['tokens'].add(token)
        self._send(
            200,
            {
                'token': token,
                'account': {'email': account['email'], 'callsign': account['callsign']},
                'rev': account['rev'],
                'sync': account['sync'],
            },
        )

    def _logout(self):
        account = self._account()
        if account is None:
            return self._error(401, 'token-invalid')
        account['tokens'].discard(str(self.headers.get('Authorization') or '')[len('Bearer ') :])
        self._send(200, {'status': 'ok'})

    def _recover_request(self, body):
        email = str(body.get('email') or '').strip().casefold()
        if not self.cloud.mail_configured:
            return self._error(503, 'not-configured')
        count = self.cloud.recover_requests.get(email, 0) + 1
        self.cloud.recover_requests[email] = count
        if count > 3:
            return self._error(429, 'rate-limited')
        if email in self.cloud.accounts:
            self.cloud.codes[email] = {'code': CODE, 'expires': time.time() + TOKEN_LIFETIME, 'attempts': 0}
        self._send(202, {'status': 'sent'})

    def _recover_confirm(self, body):
        email = str(body.get('email') or '').strip().casefold()
        password = str(body.get('password') or '')
        code = self.cloud.codes.get(email)
        if code is None or code['attempts'] >= 5:
            return self._error(401, 'code-invalid')
        if code['expires'] < time.time():
            return self._error(410, 'code-expired')
        if str(body.get('code') or '') != code['code']:
            code['attempts'] += 1
            return self._error(401, 'code-invalid')
        if len(password) < 8:
            return self._error(400, 'password-short')
        account = self.cloud.accounts.get(email)
        if account is None:
            return self._error(401, 'code-invalid')
        account['password'] = password
        account['tokens'].clear()
        del self.cloud.codes[email]
        self._send(200, {'status': 'reset'})


class CloudServiceTestCase(unittest.TestCase):
    """Starts a fresh fake service on a free loopback port for every test."""

    def setUp(self):
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), CloudHandler)
        self.cloud = FakeCloud()
        self.server.state = self.cloud
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.01), daemon=True)
        self.thread.start()
        self.base_url = f'http://127.0.0.1:{self.server.server_address[1]}'
        self.client = CloudClient(self.base_url)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


class KeyParametersTestCase(unittest.TestCase):
    """The real KDF budget: the one place where a 200000-iteration derivation is run."""

    def test_the_key_parameters_match_the_protocol_and_the_station_account(self):
        self.assertEqual(cc.DEFAULT_ITERATIONS, 200_000)
        self.assertEqual(cc.DEFAULT_ITERATIONS, account.ITERATIONS, 'one PBKDF2 budget for the whole station')
        self.assertEqual(cc.KEY_SALT, 'fpv-uhyliant-cloud:v1:')
        self.assertEqual(cc.AAD, b'fpv-uhyliant-cloud-sync-v1')
        expected = hashlib.pbkdf2_hmac('sha256', PASSWORD.encode(), (cc.KEY_SALT + EMAIL.casefold()).encode(), 200_000)
        self.assertEqual(cc.sync_key(PASSWORD, EMAIL), expected)
        self.assertEqual(len(expected), 32)


class CryptoTestCase(unittest.TestCase):
    """Crypto behaviour with a cheap iteration count; the real budget is pinned above."""

    def setUp(self):
        self.iterations = cc.DEFAULT_ITERATIONS
        cc.DEFAULT_ITERATIONS = 1_000

    def tearDown(self):
        cc.DEFAULT_ITERATIONS = self.iterations

    def test_seal_round_trip_normalises_the_email_and_is_deterministic(self):
        payload = {'servers': [{'id': 'c1', 'name': 'Орел'}], 'at': 1764500000}
        token = cc.seal(PASSWORD, EMAIL, payload)
        self.assertIsInstance(token, str)
        self.assertLessEqual(len(token), cc.MAX_CIPHER_BYTES)
        self.assertEqual(cc.open_seal(PASSWORD, EMAIL, token), payload)
        self.assertEqual(cc.open_seal(PASSWORD, ' Pilot@Example.COM ', token), payload, 'same e-mail, other case')
        self.assertEqual(cc.sync_key(PASSWORD, EMAIL), cc.sync_key(PASSWORD, EMAIL), 'stable across calls')
        self.assertEqual(cc.sync_key(PASSWORD, ' PILOT@example.com '), cc.sync_key(PASSWORD, EMAIL))

    def test_another_email_another_password_or_tampering_is_payload_invalid(self):
        token = cc.seal(PASSWORD, EMAIL, {'a': 'б'})
        for opened in (
            (PASSWORD, 'other@example.com', token),
            ('other-password', EMAIL, token),
        ):
            with self.subTest(opened=opened[:2]):
                with self.assertRaises(CloudError) as caught:
                    cc.open_seal(*opened)
                self.assertEqual(caught.exception.code, 'payload-invalid')
        raw = base64.b64decode(token)
        tampered = base64.b64encode(raw[:-1] + bytes([raw[-1] ^ 1])).decode('ascii')
        with self.assertRaises(CloudError) as caught:
            cc.open_seal(PASSWORD, EMAIL, tampered)
        self.assertEqual(caught.exception.code, 'payload-invalid')
        for bad in ('not base64 !!', '', base64.b64encode(b'short').decode('ascii'), token[:-4]):
            with self.subTest(bad=bad):
                with self.assertRaises(CloudError) as caught:
                    cc.open_seal(PASSWORD, EMAIL, bad)
                self.assertEqual(caught.exception.code, 'payload-invalid')

    def test_oversize_unserialisable_and_non_object_payloads_are_rejected(self):
        with self.assertRaises(CloudError) as caught:
            cc.seal(PASSWORD, EMAIL, {'blob': 'x' * (cc.MAX_CIPHER_BYTES + 1)})
        self.assertEqual(caught.exception.code, 'payload-invalid')
        with self.assertRaises(CloudError) as caught:
            cc.seal(PASSWORD, EMAIL, {'bad': object()})
        self.assertEqual(caught.exception.code, 'payload-invalid')
        for payload in ('just a string', ['a', 'list']):
            with self.subTest(payload=payload):
                with self.assertRaises(CloudError) as caught:
                    cc.open_seal(PASSWORD, EMAIL, cc.seal(PASSWORD, EMAIL, payload))
                self.assertEqual(caught.exception.code, 'payload-invalid')


class RegisterLoginTests(CloudServiceTestCase):
    def test_register_returns_token_account_and_an_empty_revision(self):
        answer = self.client.register(EMAIL, PASSWORD, 'Лис')
        self.assertTrue(answer['token'])
        self.assertEqual(answer['account'], {'email': EMAIL, 'callsign': 'Лис'})
        self.assertEqual(answer['rev'], 0)
        self.assertIsNone(answer['sync'])

    def test_register_rejects_a_known_email_and_a_short_password(self):
        self.client.register(EMAIL, PASSWORD, 'Лис')
        with self.assertRaises(CloudError) as caught:
            self.client.register(EMAIL, PASSWORD, 'Лис')
        self.assertEqual(caught.exception.code, 'email-known')
        self.assertEqual(caught.exception.status, 409)
        with self.assertRaises(CloudError) as caught:
            self.client.register('other@example.com', 'short', 'Лис')
        self.assertEqual(caught.exception.code, 'password-short')
        self.assertEqual(caught.exception.status, 400)

    def test_login_success_and_the_same_answer_for_a_wrong_password_or_unknown_email(self):
        self.client.register(EMAIL, PASSWORD, 'Лис')
        answer = self.client.login(EMAIL, PASSWORD)
        self.assertTrue(answer['token'])
        self.assertEqual(answer['account']['callsign'], 'Лис')
        for email, password in ((EMAIL, 'wrong-password'), ('ghost@example.com', PASSWORD)):
            with self.subTest(email=email):
                with self.assertRaises(CloudError) as caught:
                    self.client.login(email, password)
                self.assertEqual(caught.exception.code, 'password-wrong')
                self.assertEqual(caught.exception.status, 401)

    def test_requests_carry_json_and_a_bearer_token_only_when_given(self):
        token = self.client.register(EMAIL, PASSWORD, 'Лис')['token']
        self.client.get_sync(token)
        register_request, sync_request = self.cloud.requests[-2:]
        self.assertEqual(register_request['path'], '/v1/register')
        self.assertEqual(register_request['contentType'], 'application/json')
        self.assertIsNone(register_request['authorization'])
        self.assertEqual(sync_request['path'], '/v1/sync')
        self.assertEqual(sync_request['authorization'], 'Bearer ' + token)


class SyncTests(CloudServiceTestCase):
    def setUp(self):
        super().setUp()
        self.token = self.client.register(EMAIL, PASSWORD, 'Лис')['token']

    def test_get_sync_needs_a_valid_token(self):
        self.assertEqual(self.client.get_sync(self.token), {'rev': 0, 'sync': None})
        for token in ('', 'deadbeef'):
            with self.subTest(token=token):
                with self.assertRaises(CloudError) as caught:
                    self.client.get_sync(token)
                self.assertEqual(caught.exception.code, 'token-invalid')
                self.assertEqual(caught.exception.status, 401)

    def test_put_sync_bumps_the_revision_and_a_stale_revision_returns_the_current_state(self):
        first = {'servers': {'cipher': 'cipher-1', 'at': 10}, 'settings': {'cipher': 'cipher-2', 'at': 10}}
        self.assertEqual(self.client.put_sync(self.token, 0, first), {'rev': 1})
        second = {'servers': {'cipher': 'cipher-3', 'at': 20}, 'settings': None}
        with self.assertRaises(CloudError) as caught:
            self.client.put_sync(self.token, 0, second)
        error = caught.exception
        self.assertEqual(error.code, 'rev-conflict')
        self.assertEqual(error.status, 409)
        self.assertEqual(error.body['rev'], 1, 'the caller can merge against the current revision')
        self.assertEqual(error.body['sync'], first)
        self.assertEqual(self.client.put_sync(self.token, error.body['rev'], second), {'rev': 2})
        self.assertEqual(self.client.get_sync(self.token), {'rev': 2, 'sync': second})


class RecoverTests(CloudServiceTestCase):
    def setUp(self):
        super().setUp()
        self.client.register(EMAIL, PASSWORD, 'Лис')

    def test_recover_request_reports_a_missing_mail_service_and_never_enumerates(self):
        self.cloud.mail_configured = False
        with self.assertRaises(CloudError) as caught:
            self.client.recover_request(EMAIL)
        self.assertEqual(caught.exception.code, 'not-configured')
        self.assertEqual(caught.exception.status, 503)
        self.cloud.mail_configured = True
        self.assertEqual(self.client.recover_request(EMAIL), {'status': 'sent'})
        self.assertEqual(self.client.recover_request('nobody@example.com'), {'status': 'sent'})

    def test_recover_request_is_rate_limited_after_three_requests(self):
        for _ in range(3):
            self.assertEqual(self.client.recover_request(EMAIL), {'status': 'sent'})
        with self.assertRaises(CloudError) as caught:
            self.client.recover_request(EMAIL)
        self.assertEqual(caught.exception.code, 'rate-limited')
        self.assertEqual(caught.exception.status, 429)

    def test_recover_confirm_reports_bad_expired_and_successful_codes(self):
        with self.assertRaises(CloudError) as caught:
            self.client.recover_confirm(EMAIL, '000000', 'new-password-1')
        self.assertEqual(caught.exception.code, 'code-invalid')
        self.client.recover_request(EMAIL)
        record = self.cloud.codes[EMAIL.casefold()]
        record['expires'] = time.time() - 1
        with self.assertRaises(CloudError) as caught:
            self.client.recover_confirm(EMAIL, CODE, 'new-password-1')
        self.assertEqual(caught.exception.code, 'code-expired')
        self.assertEqual(caught.exception.status, 410)
        record['expires'] = time.time() + TOKEN_LIFETIME
        self.assertEqual(self.client.recover_confirm(EMAIL, CODE, 'new-password-1'), {'status': 'reset'})
        self.assertEqual(self.client.login(EMAIL, 'new-password-1')['account']['callsign'], 'Лис')


class LogoutTests(CloudServiceTestCase):
    def test_logout_revokes_the_token(self):
        token = self.client.register(EMAIL, PASSWORD, 'Лис')['token']
        self.assertEqual(self.client.logout(token), {'status': 'ok'})
        with self.assertRaises(CloudError) as caught:
            self.client.get_sync(token)
        self.assertEqual(caught.exception.code, 'token-invalid')
        self.assertEqual(caught.exception.status, 401)


class ConfigurationTests(unittest.TestCase):
    def test_cloud_url_prefers_the_environment_and_strips_the_trailing_slash(self):
        class Settings:
            def __init__(self, value):
                self._value = value

            def value(self, key):
                return self._value if key == cc.URL_SETTING else ''

        self.assertEqual(cc.cloud_url(environ={}), '', 'nothing configured')
        self.assertEqual(
            cc.cloud_url(Settings(' https://cloud.example.com/ '), environ={}), 'https://cloud.example.com'
        )
        self.assertEqual(cc.cloud_url(Settings(''), environ={'FPV_UHYLIANT_CLOUD_URL': ''}), '')
        self.assertEqual(
            cc.cloud_url(
                Settings('https://settings.example.com/'),
                environ={'FPV_UHYLIANT_CLOUD_URL': ' https://env.example.com/ '},
            ),
            'https://env.example.com',
            'the environment wins',
        )
        self.assertEqual(CloudClient(' http://127.0.0.1:9/ ').url, 'http://127.0.0.1:9')

    def test_an_unconfigured_client_never_calls_http(self):
        calls = []

        def http(*args, **kwargs):
            calls.append(args)
            return 500, {}

        client = CloudClient('', http=http)
        for call in (
            lambda: client.login(EMAIL, PASSWORD),
            lambda: client.get_sync('token'),
            lambda: client.logout('token'),
        ):
            with self.subTest(call=call):
                with self.assertRaises(CloudError) as caught:
                    call()
                self.assertEqual(caught.exception.code, 'cloud-not-configured')
        self.assertEqual(calls, [])
        self.assertEqual(client.url, '')

    def test_a_closed_loopback_port_is_unreachable(self):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        client = CloudClient(f'http://127.0.0.1:{port}', timeout=2)
        with self.assertRaises(CloudError) as caught:
            client.get_sync('secret-token-value')
        self.assertEqual(caught.exception.code, 'unreachable')
        self.assertEqual(caught.exception.status, 0)
        self.assertNotIn('secret-token-value', repr(caught.exception))


class SecretsTests(CloudServiceTestCase):
    def test_no_exception_text_or_repr_leaks_a_password_a_token_or_the_sealed_content(self):
        token = self.client.register(EMAIL, PASSWORD, 'Лис')['token']
        sealed = cc.seal(PASSWORD, EMAIL, {'servers': {'cipher': 'inner', 'at': 1}})
        self.client.logout(token)
        errors = []
        with self.assertRaises(CloudError) as caught:
            self.client.login(EMAIL, PASSWORD + '-wrong')
        errors.append(caught.exception)
        with self.assertRaises(CloudError) as caught:
            self.client.get_sync(token)
        errors.append(caught.exception)
        fresh = self.client.login(EMAIL, PASSWORD)['token']
        self.assertEqual(self.client.put_sync(fresh, 0, {'servers': {'cipher': 'old', 'at': 1}}), {'rev': 1})
        with self.assertRaises(CloudError) as caught:
            self.client.put_sync(fresh, 0, {'servers': {'cipher': sealed, 'at': 2}, 'settings': None})
        revoked = caught.exception
        self.assertEqual(revoked.code, 'rev-conflict')
        self.assertIn('sync', revoked.body, 'the caller still gets the mergeable state on the body')
        errors.append(revoked)
        for error in errors:
            text = str(error) + repr(error) + repr(error.args)
            for secret in (PASSWORD, token, fresh, sealed):
                self.assertNotIn(secret, text)


if __name__ == '__main__':
    unittest.main()
