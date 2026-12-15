"""This PC's hub id in the rendezvous uh-meet: the value for the worker secret TURN_HUBS (audit 2026-12-15, B5).

python tools/meet_hub_id.py            (reads the hub's public key the station keeps)
python tools/meet_hub_id.py <key>      (any hub's WireGuard public key)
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


def main(argv) -> int:
    key = argv[1] if len(argv) > 1 else ''
    if not key:
        try:
            key = HUB_PUB.read_text(encoding='ascii').strip()
        except OSError:
            print('No hub on this PC (' + str(HUB_PUB) + ').')
            return 1
    print(hub_id(key))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
