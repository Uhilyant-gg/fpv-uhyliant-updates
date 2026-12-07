"""Short invitation code of a group server, with a check letter.

The code carries the server's lobby network (16 hex digits: the first ten are the server's own
ZeroTier address, so the network can only be the server's) and a secret the server checks.
Crockford base32 (no I, L, O, U), grouped by five: XXXXX-XXXXX-XXXXX-XXXXX.
"""

import secrets

ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'
NET_CHARS = 13  # 64 bits
SECRET_CHARS = 6  # 30 bits
LENGTH = NET_CHARS + SECRET_CHARS + 1


def _encode(value, chars):
    out = []
    for _ in range(chars):
        out.append(ALPHABET[value & 31])
        value >>= 5
    return ''.join(reversed(out))


def _decode(text):
    value = 0
    for ch in text:
        value = value * 32 + ALPHABET.index(ch)
    return value


def _check(body):
    return ALPHABET[sum((i + 1) * ALPHABET.index(c) for i, c in enumerate(body)) % 32]


def new_secret():
    return _encode(secrets.randbits(30), SECRET_CHARS)


def make(network_id, secret):
    body = _encode(int(network_id, 16), NET_CHARS) + secret
    raw = body + _check(body)
    return '-'.join(raw[i : i + 5] for i in range(0, LENGTH, 5))


def parse(code):
    """(network_id, secret) or ValueError. Accepts lower case, spaces, O/I/L typed for 0/1."""
    text = str(code or '').upper().replace('-', '').replace(' ', '')
    text = text.replace('O', '0').replace('I', '1').replace('L', '1')
    if len(text) != LENGTH or any(c not in ALPHABET for c in text):
        raise ValueError('invite-code-invalid')
    body, check = text[:-1], text[-1]
    if _check(body) != check:
        raise ValueError('invite-code-invalid')
    network = _decode(body[:NET_CHARS])
    if network >> 64:
        raise ValueError('invite-code-invalid')
    return f'{network:016x}', body[NET_CHARS:]


# --- a WireGuard group (owner, 2026-12-07): no ZeroTier, the group PC is the hub -----------------------------------
# The code carries everything a member's station needs, so the pilot only pastes it: the hub's public key, its
# addresses (public IPv4, IPv6, the LAN address, in the order the station tries them) and a secret. The secret
# both lets the station into the hub's «lobby» (a WireGuard key made from it, which reaches only the group server's
# join request) and is checked by the server. It starts with «W» (a ZeroTier code never does) and is longer: the
# pilot copies and pastes it, never types it.
WG_PREFIX = 'W'
WG_VERSION = 1
WG_SECRET_BYTES = 10  # 80 bits
WG_MAX_ENDPOINTS = 4


def new_wireguard_secret():
    return secrets.token_bytes(WG_SECRET_BYTES).hex()


def _bytes_to_text(data):
    value = int.from_bytes(data, 'big')
    chars = (len(data) * 8 + 4) // 5
    return _encode(value, chars)


def _text_to_bytes(text, size):
    value = _decode(text)
    if value >> (size * 8):
        raise ValueError('invite-code-invalid')
    return value.to_bytes(size, 'big')


def _endpoint_bytes(endpoint):
    import ipaddress

    text = str(endpoint)
    host, _, port = text.rpartition(':')
    host = host.strip('[]')
    address = ipaddress.ip_address(host)
    port = int(port)
    if not 0 < port < 65536:
        raise ValueError('bad port')
    return bytes([address.version]) + address.packed + port.to_bytes(2, 'big')


def make_wireguard(secret_hex, hub_key, endpoints):
    """The code of a WireGuard group. endpoints: «1.2.3.4:51847» / «[2001:db8::1]:51847»."""
    import base64
    import hashlib

    secret = bytes.fromhex(secret_hex)
    key = base64.b64decode(str(hub_key), validate=True)
    if len(secret) != WG_SECRET_BYTES or len(key) != 32:
        raise ValueError('bad wireguard invite')
    points = [_endpoint_bytes(e) for e in list(endpoints or ())[:WG_MAX_ENDPOINTS]]
    if not points:
        raise ValueError('no endpoint')
    payload = bytes([WG_VERSION]) + secret + key + bytes([len(points)]) + b''.join(points)
    payload += hashlib.sha256(payload).digest()[:3]
    body = WG_PREFIX + _bytes_to_text(payload)
    return '-'.join(body[i : i + 5] for i in range(0, len(body), 5))


def _normal(code):
    text = str(code or '').upper().replace('-', '').replace(' ', '').replace('\n', '').replace('\r', '')
    return text.replace('O', '0').replace('I', '1').replace('L', '1')


def is_wireguard(code):
    return _normal(code).startswith(WG_PREFIX)


def parse_wireguard(code):
    """{secret (hex), hubKey, endpoints} of a WireGuard group's code, or ValueError."""
    import base64
    import hashlib
    import ipaddress

    text = _normal(code)
    if not text.startswith(WG_PREFIX) or any(c not in ALPHABET for c in text[1:]) or len(text) > 300:
        raise ValueError('invite-code-invalid')
    body = text[1:]
    size = len(body) * 5 // 8
    try:
        data = _text_to_bytes(body, size)
    except ValueError:
        raise ValueError('invite-code-invalid') from None
    if len(body) != (size * 8 + 4) // 5 or size < 1 + WG_SECRET_BYTES + 32 + 1 + 3:
        raise ValueError('invite-code-invalid')
    payload, check = data[:-3], data[-3:]
    if hashlib.sha256(payload).digest()[:3] != check or payload[0] != WG_VERSION:
        raise ValueError('invite-code-invalid')
    secret = payload[1 : 1 + WG_SECRET_BYTES]
    key = payload[1 + WG_SECRET_BYTES : 1 + WG_SECRET_BYTES + 32]
    rest = payload[1 + WG_SECRET_BYTES + 32 :]
    count, rest = rest[0], rest[1:]
    endpoints = []
    for _ in range(min(count, WG_MAX_ENDPOINTS)):
        if not rest or rest[0] not in (4, 6):
            raise ValueError('invite-code-invalid')
        n = 4 if rest[0] == 4 else 16
        if len(rest) < 1 + n + 2:
            raise ValueError('invite-code-invalid')
        address = ipaddress.ip_address(rest[1 : 1 + n])
        port = int.from_bytes(rest[1 + n : 3 + n], 'big')
        endpoints.append(f'{address}:{port}' if n == 4 else f'[{address}]:{port}')
        rest = rest[3 + n :]
    if rest or not endpoints or len(endpoints) != count:
        raise ValueError('invite-code-invalid')
    return {'secret': secret.hex(), 'hubKey': base64.b64encode(key).decode('ascii'), 'endpoints': endpoints}


def lobby_keys(secret_hex):
    """(private, public) WireGuard keys of the group's lobby, made from the code's secret: whoever has the code may
    enter the lobby; it reaches only the group server's join request."""
    import base64
    import hashlib

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    seed = bytearray(hashlib.sha256(b'fpv-uhyliant-lobby' + bytes.fromhex(secret_hex)).digest())
    seed[0] &= 248  # clamped as WireGuard keeps its private keys
    seed[31] = (seed[31] & 127) | 64
    private = X25519PrivateKey.from_private_bytes(bytes(seed))
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(bytes(seed)).decode('ascii'), base64.b64encode(public).decode('ascii')
