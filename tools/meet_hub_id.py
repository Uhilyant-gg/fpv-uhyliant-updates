"""This PC's hub id in the rendezvous uh-meet: the value for the worker secret TURN_HUBS (audit 2026-12-15, B5).

python tools/meet_hub_id.py            (this PC's hub: its secret id made from the write token in Credential Manager,
                                        then the older public one, comma-separated — put on the CLIPBOARD, never
                                        printed; paste both into TURN_HUBS)
python tools/meet_hub_id.py <key>      (any hub's WireGuard public key: its older public id only)
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'app'))


def hub_pub(env=None) -> Path:
    """Where the hub's public key lies: asked of Windows, as the station does (the environment of a .cmd may name
    another folder). «state» since the direct tunnels (the SYSTEM task's own folder); «request» on a station set up
    before them."""
    from wireguard_hub import program_data

    folder = program_data(env) / 'FPV-Uhyliant' / 'wireguard'
    now = folder / 'state' / 'hub.pub'
    try:
        return now if now.is_file() else folder / 'request' / 'hub.pub'
    except OSError:
        return now  # closed to this Windows account: reading it says so


def hub_id(public_key: str) -> str:
    """meet.id_for: sha256 of the key, its first 32 hex digits."""
    return hashlib.sha256(str(public_key).strip().encode('ascii')).hexdigest()[:32]


def secret_id(public_key: str, token: str) -> str:
    """meet.hub_id_for: the hub's secret id (audit 2026-12-18), made from its write token."""
    text = 'uh-meet-hub-2\n' + token.strip() + '\n' + str(public_key).strip()
    return hashlib.sha256(text.encode('ascii', 'ignore')).hexdigest()[:32]


def kept_token() -> str:
    """The hub's write token from Windows Credential Manager ('' when there is none: an older station)."""
    try:
        from windows_secret_store import WindowsCredentialSecretStore

        stored = WindowsCredentialSecretStore().get('station/meet-hub-token')
    except Exception:  # noqa: BLE001 - no vault here
        stored = None
    return bytes(stored).decode('ascii', 'ignore') if stored else ''


def main(argv) -> int:
    key = argv[1] if len(argv) > 1 else ''
    if key:
        print(hub_id(key))  # another hub's key: only its older public id can be told from here
        return 0
    path = hub_pub()
    try:
        key = path.read_text(encoding='ascii').strip()
    except OSError:
        print('No hub on this PC (' + str(path) + ').')
        return 1
    token = kept_token()
    if not token:
        print(hub_id(key))  # a station before the secret id: only the older public one
        return 0
    # The secret id lets anyone read where this PC is: never shown on the screen (it would stay in the terminal's
    # history), only put on the clipboard for the wrangler prompt. With the older one, for a station before 2.1.38.
    value = secret_id(key, token) + ',' + hub_id(key)
    try:
        subprocess.run(['clip'], input=value.encode('ascii'), check=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        print('Could not put the id on the clipboard (run this on the group PC, Windows).')
        return 1
    print('The hub ids (secret,old) are on the clipboard: paste them (Ctrl+V) into the wrangler prompt.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
