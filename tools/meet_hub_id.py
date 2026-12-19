"""This PC's hub id in the rendezvous uh-meet: the value for the worker secret TURN_HUBS (audit 2026-12-15, B5).

python tools/meet_hub_id.py            (this PC's hub: its secret id made from the write token in Credential Manager,
                                        then the older public one, comma-separated — put both into TURN_HUBS)
python tools/meet_hub_id.py <key>      (any hub's WireGuard public key: its older public id only)
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

HUB_PUB = (
    Path(os.environ.get('ProgramData') or r'C:\ProgramData') / 'FPV-Uhyliant' / 'wireguard' / 'request' / 'hub.pub'
)


def hub_id(public_key: str) -> str:
    """meet.id_for: sha256 of the key, its first 32 hex digits."""
    return hashlib.sha256(str(public_key).strip().encode('ascii')).hexdigest()[:32]


def secret_id(public_key: str, token: str) -> str:
    """meet.hub_id_for: the hub's secret id (audit 2026-12-18), made from its write token."""
    text = 'uh-meet-hub-2\n' + token.strip() + '\n' + str(public_key).strip()
    return hashlib.sha256(text.encode('ascii', 'ignore')).hexdigest()[:32]


def kept_token() -> str:
    """The hub's write token from Windows Credential Manager ('' when there is none: an older station)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'app'))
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
    try:
        key = HUB_PUB.read_text(encoding='ascii').strip()
    except OSError:
        print('No hub on this PC (' + str(HUB_PUB) + ').')
        return 1
    token = kept_token()
    # Both: the station asks with the secret one; the older one for a station before 2.1.38.
    print(','.join([secret_id(key, token), hub_id(key)] if token else [hub_id(key)]))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
