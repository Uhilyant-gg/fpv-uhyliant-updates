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
