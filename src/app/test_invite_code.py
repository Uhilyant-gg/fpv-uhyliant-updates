import pytest

import invite_code


def test_round_trip_and_tolerant_typing():
    code = invite_code.make('8056c2e21c000001', 'K3M9QP')
    assert len(code) == 23 and code.count('-') == 3
    assert invite_code.parse(code) == ('8056c2e21c000001', 'K3M9QP')
    assert invite_code.parse(' ' + code.lower().replace('-', ' ') + ' ') == ('8056c2e21c000001', 'K3M9QP')


def test_a_typo_is_caught():
    code = invite_code.make('ffffffffffffffff', invite_code.new_secret())
    wrong = code[:3] + ('A' if code[3] != 'A' else 'B') + code[4:]
    with pytest.raises(ValueError):
        invite_code.parse(wrong)
    with pytest.raises(ValueError):
        invite_code.parse('ABC')


# --- a WireGuard group's code (owner, 2026-12-07) ------------------------------------------------------------------
HUB_KEY = 'q8EDPH4Fs00QNRRzSdlsETdFkqaL6m0c5E7Qngyr4DA='
POINTS = ['93.184.216.34:51847', '[2001:db8::5]:51847', '192.168.1.10:51847']


def test_wireguard_code_carries_everything_a_member_needs():
    secret = invite_code.new_wireguard_secret()
    code = invite_code.make_wireguard(secret, HUB_KEY, POINTS)
    assert code.startswith('W') and invite_code.is_wireguard(code) and not invite_code.is_wireguard('8056C-2E21C')
    assert invite_code.parse_wireguard(code) == {'secret': secret, 'hubKey': HUB_KEY, 'endpoints': POINTS}
    # pasted with line breaks, lower case, spaces: still the same
    messy = '\n'.join(code.lower()[i : i + 20] for i in range(0, len(code), 20)).replace('-', ' ')
    assert invite_code.parse_wireguard(messy)['hubKey'] == HUB_KEY
    # one kind of code is never taken for the other
    with pytest.raises(ValueError):
        invite_code.parse(code)
    with pytest.raises(ValueError):
        invite_code.parse_wireguard(invite_code.make('8056c2e21c000001', 'K3M9QP'))


def test_wireguard_code_typos_and_bad_parts_are_refused():
    code = invite_code.make_wireguard(invite_code.new_wireguard_secret(), HUB_KEY, POINTS[:1])
    i = 9
    wrong = code[:i] + ('A' if code[i] != 'A' else 'B') + code[i + 1 :]
    for bad in (wrong, code[:-2], code + 'A', 'W', 'WXYZ'):
        with pytest.raises(ValueError):
            invite_code.parse_wireguard(bad)
    for args in (('00', HUB_KEY, POINTS), ('aa' * 10, 'short', POINTS), ('aa' * 10, HUB_KEY, [])):
        with pytest.raises(ValueError):
            invite_code.make_wireguard(*args)
    with pytest.raises(ValueError):
        invite_code.make_wireguard('aa' * 10, HUB_KEY, ['1.2.3.4:0'])
    # at most 4 addresses
    many = [f'10.0.0.{n}:51847' for n in range(1, 7)]
    assert len(invite_code.parse_wireguard(invite_code.make_wireguard('aa' * 10, HUB_KEY, many))['endpoints']) == 4


def test_lobby_keys_come_from_the_secret():
    import base64

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    private, public = invite_code.lobby_keys('11' * 10)
    assert invite_code.lobby_keys('11' * 10) == (private, public)
    assert invite_code.lobby_keys('22' * 10)[1] != public
    raw = base64.b64decode(private)
    assert len(raw) == 32 and raw[0] & 7 == 0 and raw[31] & 0xC0 == 0x40  # clamped like WireGuard's own keys
    derived = X25519PrivateKey.from_private_bytes(raw).public_key()
    assert (
        base64.b64encode(derived.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
        == public
    )
