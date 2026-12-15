"""Release check of the camera firmware pin (src/app/firmware_pin.py), run by the release pipeline after the agent build.

Owner, 2026-12-15: «версії прошивки камери і прошивки станції мають збігатися». Station X.Y.Z ships Uhiles X.Y.Z
(firmware tag vX.Y.Z, its os-release UHYLIANT_VERSION=X.Y.Z), and that image carries this release's own agent byte for
byte (pin «agent_md5» = the image's /usr/bin/uhagent, from the firmware release's manifest.json), so the station never
writes its agent over the image's one after an update.

    python tools/check_release_pin.py          exit 1 and the reasons when the pin breaks the rule
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT = ROOT / "src" / "app" / "agent" / "uhagent-armv7"


def problems(version: str, pins: dict, agent: bytes | None) -> list[str]:
    """What is wrong with the pins for station ``version`` (empty = fine); ``agent`` = this build's ARM agent."""
    out = []
    md5 = hashlib.md5(agent).hexdigest() if agent is not None else None
    for chip, pin in pins.items():
        if pin.get("version") != version:
            out.append(f"{chip}: Uhiles {pin.get('version')} pinned, the station is {version} (they must be the same)")
        if pin.get("build") != f"v{version}" or f"/v{version}/" not in str(pin.get("url", "")):
            out.append(f"{chip}: build/url must be the firmware tag v{version}")
        if not pin.get("agent_md5"):
            out.append(f"{chip}: no agent_md5 (the image's /usr/bin/uhagent, manifest.json of the firmware release)")
        elif md5 is None:
            out.append(f"{chip}: the station's agent is not built (tools/build_agent.py)")
        elif pin["agent_md5"] != md5:
            out.append(
                f"{chip}: the image's agent {pin['agent_md5']} is not this station's {md5}: run tools/sync_agent.py in"
                " fpv-uhyliant-firmware at this commit, tag the image again, pin it"
            )
    return out


def main() -> int:
    sys.path.insert(0, str(ROOT / "src" / "app"))
    import firmware_pin
    import version

    found = problems(version.VERSION, firmware_pin.OWN, AGENT.read_bytes() if AGENT.is_file() else None)
    for line in found:
        print(f"ERROR: {line}", file=sys.stderr)
    if not found:
        print(f"firmware pin: Uhiles {version.VERSION}, the image carries this station's agent")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
