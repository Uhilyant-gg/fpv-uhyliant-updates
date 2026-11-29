"""Group server on the owner's station: its ZeroTier networks, join requests and members.

The server is the network controller of two ZeroTier networks:
- the main network of the group: approved stations and the group's cameras;
- the lobby: anyone with the invitation code may enter it, and in it reach only this server, to
  ask to join. Cameras never join the lobby.

A joining station sends its call sign, e-mail and station name to this server over the lobby.
Its ZeroTier address is not taken from the request but from where the request came from: with
RFC4193 addressing the sender's IPv6 address contains its node ID, and ZeroTier guarantees it.
The owner approves or declines; an approved station is authorised in the main network.
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import invite_code
import zerotier_local as zt

PORT = 47600
MAX_PENDING = 20
MAX_BODY = 65536
FLIGHT_HOLD = 45
CAMERA_KEYS = (
    'id',
    'name',
    'type',
    'host',
    'port',
    'connection',
    'identity',
    'streams',
    'links',
    'archived',
    'updatedAt',
)


def network_body(name):
    return {
        'name': name[:60],
        'private': True,
        'v6AssignMode': {'rfc4193': True, '6plane': False, 'zt': False},
        'v4AssignMode': {'zt': False},
        'rules': [{'type': 'ACTION_ACCEPT'}],
    }


def sender_node(address, network_id):
    """Node ID of a sender inside the network's RFC4193 range, or ''."""
    try:
        packed = ipaddress.IPv6Address(str(address).split('%')[0]).packed
    except ValueError:
        return ''
    prefix = bytes.fromhex('fd' + network_id + '9993')
    return packed[11:].hex() if packed[:11] == prefix else ''


def clean(value, limit=60):
    return ' '.join(str(value or '').split())[:limit]


class GroupServerState:
    """The server's networks, code, members and requests, kept in one JSON file."""

    def __init__(self, path, controller, clock=time.time):
        self.path = Path(path)
        self.zt = controller
        self.clock = clock
        self.lock = threading.RLock()
        try:
            self.data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault('members', {})
        self.data.setdefault('requests', {})

    # --- storage --------------------------------------------------------------
    def save(self):
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + '.tmp')
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding='utf-8')
            os.replace(tmp, self.path)

    @property
    def ready(self):
        return bool(self.data.get('mainNetwork') and self.data.get('lobbyNetwork'))

    @property
    def node_id(self):
        return self.data.get('nodeId', '')

    def invite(self):
        if not self.ready:
            return ''
        return invite_code.make(self.data['lobbyNetwork'], self.data['secret'])

    # --- creation ---------------------------------------------------------------
    def create(self, name, owner):
        """Create both networks, join them and authorise this station. Returns '' or a reason."""
        with self.lock:
            if self.ready:
                return ''
            try:
                status = self.zt.call('GET', '/status') or {}
                node = zt.validate_node_id(status.get('address'))
            except (OSError, ValueError):
                return 'ZeroTier не працює на цьому комп’ютері. Встановіть і запустіть ZeroTier.'
            try:
                main = self.zt.call('POST', f'/controller/network/{node}______', network_body(name or 'FPV Uhyliant'))
                lobby = self.zt.call(
                    'POST', f'/controller/network/{node}______', network_body((name or 'FPV') + ' лобі')
                )
                main_id, lobby_id = zt.validate_network_id(main.get('id')), zt.validate_network_id(lobby.get('id'))
                for network in (main_id, lobby_id):
                    self.zt.call('POST', f'/controller/network/{network}/member/{node}', {'authorized': True})
                    self.zt.call('POST', f'/network/{network}', {})
            except (OSError, ValueError, AttributeError):
                return 'ZeroTier не дав створити мережу. Оновіть ZeroTier до останньої версії.'
            self.data.update(
                name=clean(name) or 'FPV Uhyliant',
                nodeId=node,
                mainNetwork=main_id,
                lobbyNetwork=lobby_id,
                secret=invite_code.new_secret(),
                created=int(self.clock()),
            )
            self.data['members'][node] = dict(owner, nodeId=node, role='owner', since=int(self.clock()))
            self.save()
            return ''

    def new_code(self):
        with self.lock:
            self.data['secret'] = invite_code.new_secret()
            self.save()

    # --- the lobby ----------------------------------------------------------------
    def admit_lobby(self):
        """Let everybody waiting in the lobby in; the lobby reaches nothing but this server."""
        if not self.ready:
            return 0
        lobby = self.data['lobbyNetwork']
        try:
            members = self.zt.call('GET', f'/controller/network/{lobby}/member') or {}
        except (OSError, ValueError):
            return 0
        admitted = 0
        for member in members:
            try:
                info = self.zt.call('GET', f'/controller/network/{lobby}/member/{member}') or {}
                if not info.get('authorized'):
                    self.zt.call('POST', f'/controller/network/{lobby}/member/{member}', {'authorized': True})
                    admitted += 1
            except (OSError, ValueError):
                continue
        return admitted

    # --- requests -------------------------------------------------------------------
    def request(self, node, body):
        """A join request from a station in the lobby. Returns (http status, answer)."""
        with self.lock:
            if not self.ready:
                return 503, {'error': 'not-ready'}
            if not hmac.compare_digest(str(body.get('secret', '')), self.data['secret']):
                return 403, {'error': 'code'}
            if node in self.data['members']:
                return 200, {'requestId': '', 'status': 'approved', 'mainNetwork': self.data['mainNetwork']}
            for rid, req in self.data['requests'].items():
                if req['nodeId'] == node and req['status'] == 'pending':
                    return 200, {'requestId': rid, 'status': 'pending'}
            pending = sum(1 for r in self.data['requests'].values() if r['status'] == 'pending')
            if pending >= MAX_PENDING:
                return 429, {'error': 'busy'}
            callsign = clean(body.get('callsign'), 40)
            if not callsign:
                return 400, {'error': 'callsign'}
            rid = uuid.uuid4().hex[:12]
            self.data['requests'][rid] = {
                'nodeId': node,
                'callsign': callsign,
                'email': clean(body.get('email'), 120),
                'stationName': clean(body.get('stationName'), 40),
                'status': 'pending',
                'at': int(self.clock()),
            }
            self.save()
            return 200, {'requestId': rid, 'status': 'pending'}

    def request_status(self, node, rid):
        with self.lock:
            req = self.data['requests'].get(rid)
            if req is None or req['nodeId'] != node:
                return 404, {'error': 'unknown'}
            answer = {'requestId': rid, 'status': req['status'], 'serverName': self.data.get('name', '')}
            if req['status'] == 'approved':
                answer['mainNetwork'] = self.data['mainNetwork']
            return 200, answer

    def decide(self, rid, approve):
        with self.lock:
            req = self.data['requests'].get(rid)
            if req is None or req['status'] != 'pending':
                return False
            if approve:
                try:
                    self.zt.call(
                        'POST',
                        f"/controller/network/{self.data['mainNetwork']}/member/{req['nodeId']}",
                        {'authorized': True, 'name': req['callsign']},
                    )
                except (OSError, ValueError):
                    return False
                self.data['members'][req['nodeId']] = {
                    'nodeId': req['nodeId'],
                    'callsign': req['callsign'],
                    'email': req['email'],
                    'stationName': req['stationName'],
                    'role': 'pilot',
                    'since': int(self.clock()),
                }
            req['status'] = 'approved' if approve else 'declined'
            self.save()
            return True

    def remove(self, node):
        """Take a station out of the group: it loses the main network at once."""
        with self.lock:
            member = self.data['members'].get(node)
            if member is None or member.get('role') == 'owner':
                return False
            try:
                self.zt.call(
                    'POST', f"/controller/network/{self.data['mainNetwork']}/member/{node}", {'authorized': False}
                )
            except (OSError, ValueError):
                return False
            del self.data['members'][node]
            self.save()
            return True

    # --- the group's cameras and who flies them ----------------------------------------
    def member(self, node):
        return self.data['members'].get(node)

    def cameras(self):
        with self.lock:
            now = self.clock()
            flights = {cid: f for cid, f in self.data.setdefault('flights', {}).items() if f.get('until', 0) > now}
            out = []
            for record in self.data.setdefault('cameras', {}).values():
                item = dict(record)
                flight = flights.get(record['id'])
                item['flyingBy'] = flight['callsign'] if flight else ''
                item['flyingNode'] = flight['node'] if flight else ''
                out.append(item)
            return out

    def put_camera(self, node, record):
        """A member adds or changes a camera of the group; the newer change wins."""
        with self.lock:
            member = self.member(node)
            if member is None or not isinstance(record, dict):
                return 403, {'error': 'member'}
            cid = clean(record.get('id'), 64)
            if not cid or not clean(record.get('name')):
                return 400, {'error': 'camera'}
            cameras = self.data.setdefault('cameras', {})
            old = cameras.get(cid)
            if old is not None and int(record.get('updatedAt') or 0) < int(old.get('updatedAt') or 0):
                return 200, {'camera': old, 'kept': 'newer'}
            stored = {k: record[k] for k in CAMERA_KEYS if k in record}
            stored['id'] = cid
            stored['addedBy'] = old['addedBy'] if old else member.get('callsign', '')
            stored['updatedAt'] = int(record.get('updatedAt') or self.clock())
            stored['changedBy'] = member.get('callsign', '')
            cameras[cid] = stored
            self.save()
            return 200, {'camera': stored}

    def flight(self, node, camera_id, active):
        """Take (or keep) a camera for a flight, or give it back. The lock lasts FLIGHT_HOLD s."""
        with self.lock:
            member = self.member(node)
            if member is None:
                return 403, {'error': 'member'}
            flights = self.data.setdefault('flights', {})
            now = self.clock()
            current = flights.get(camera_id)
            if current and current.get('until', 0) > now and current['node'] != node:
                return 409, {'error': 'busy', 'flyingBy': current['callsign']}
            if active:
                flights[camera_id] = {'node': node, 'callsign': member.get('callsign', ''), 'until': now + FLIGHT_HOLD}
            else:
                flights.pop(camera_id, None)
            return 200, {'ok': True}

    def authorize_camera(self, node, camera_node):
        """A member put a camera into the group's network: let it in."""
        with self.lock:
            if self.member(node) is None:
                return 403, {'error': 'member'}
            try:
                camera_node = zt.validate_node_id(camera_node)
                self.zt.call(
                    'POST',
                    f"/controller/network/{self.data['mainNetwork']}/member/{camera_node}",
                    {'authorized': True, 'name': 'camera'},
                )
            except (OSError, ValueError):
                return 400, {'error': 'camera'}
            return 200, {'ok': True}

    def pending(self):
        return [dict(r, requestId=k) for k, r in self.data['requests'].items() if r['status'] == 'pending']

    def members(self):
        return sorted(self.data['members'].values(), key=lambda m: (m.get('role') != 'owner', m.get('callsign', '')))


def make_handler(state, node_of, member_of=None):
    """HTTP handler; node_of(address) gives the sender's node ID or '' when it is not ours;
    member_of(address) gives it only for an approved station on the group's main network."""
    member_of = member_of or (lambda address: node_of(address) if state.member(node_of(address)) else '')

    class Handler(BaseHTTPRequestHandler):
        server_version = 'FPV-Uhyliant-Group'

        def log_message(self, *args):
            pass

        def _answer(self, code, payload):
            data = json.dumps(payload).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _node(self):
            node = node_of(self.client_address[0])
            if not node:
                self._answer(403, {'error': 'network'})
            return node

        def _body(self):
            length = int(self.headers.get('Content-Length') or 0)
            if length <= 0 or length > MAX_BODY:
                return None
            try:
                body = json.loads(self.rfile.read(length).decode('utf-8'))
            except ValueError:
                return None
            return body if isinstance(body, dict) else None

        def do_POST(self):
            node = self._node()
            if not node:
                return
            if self.path == '/v1/join':
                body = self._body()
                return (
                    self._answer(*state.request(node, body))
                    if body is not None
                    else self._answer(400, {'error': 'body'})
                )
            member = member_of(self.client_address[0])
            if not member:
                return self._answer(403, {'error': 'member'})
            body = self._body()
            if body is None:
                return self._answer(400, {'error': 'body'})
            if self.path == '/v1/cameras':
                return self._answer(*state.put_camera(member, body.get('camera')))
            if self.path == '/v1/flight':
                return self._answer(*state.flight(member, clean(body.get('cameraId'), 64), bool(body.get('active'))))
            if self.path == '/v1/camera-node':
                return self._answer(*state.authorize_camera(member, body.get('node')))
            self._answer(404, {'error': 'path'})

        def do_GET(self):
            node = self._node()
            if not node:
                return
            parts = self.path.strip('/').split('/')
            if len(parts) == 3 and parts[:2] == ['v1', 'join']:
                return self._answer(*state.request_status(node, parts[2]))
            if parts == ['v1', 'cameras']:
                member = member_of(self.client_address[0])
                if not member:
                    return self._answer(403, {'error': 'member'})
                return self._answer(200, {'cameras': state.cameras()})
            if parts == ['v1', 'hello']:
                return self._answer(200, {'name': state.data.get('name', ''), 'server': state.node_id})
            self._answer(404, {'error': 'path'})

    return Handler


class DualStackServer(ThreadingHTTPServer):
    address_family = __import__('socket').AF_INET6
    daemon_threads = True

    def server_bind(self):
        import socket

        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        except (AttributeError, OSError):
            pass
        super().server_bind()


def node_resolver(state):
    def node_of(address):
        for network in (state.data.get('lobbyNetwork'), state.data.get('mainNetwork')):
            if network:
                node = sender_node(address, network)
                if node:
                    return node
        return ''

    return node_of


def member_resolver(state):
    def member_of(address):
        network = state.data.get('mainNetwork')
        node = sender_node(address, network) if network else ''
        return node if node and state.member(node) else ''

    return member_of


def start_http(state, port=PORT, host='::', node_of=None):
    """Serve the group API on the ZeroTier networks of the group (senders elsewhere are refused).
    The lobby reaches only the join requests; the group's data only approved stations on the main network."""
    server = DualStackServer((host, port), make_handler(state, node_of or node_resolver(state), member_resolver(state)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
