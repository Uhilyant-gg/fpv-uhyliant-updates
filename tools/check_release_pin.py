"""Release check of the camera firmware pin (src/app/firmware_pin.py), run by the release pipeline after the agent build.

Owner, 2026-12-15: «версії прошивки камери і прошивки станції мають збігатися». Station X.Y.Z ships Uhiles X.Y.Z
(firmware tag vX.Y.Z, its os-release UHYLIANT_VERSION=X.Y.Z), and that image carries this release's own agent byte for
byte (pin «agent_md5» = the image's /usr/bin/uhagent, from the firmware release's manifest.json), so the station never
writes its agent over the image's one after an update.

    python tools/check_release_pin.py          exit 1 and the reasons when the pin breaks the rule
    python tools/check_release_pin.py --published       the same, and the pin against the published firmware release
    python tools/check_release_pin.py --published-only  only that (no agent needed: any time, any commit)

The published check (audit 2.1.48, R4) downloads the pinned package and the release's manifest.json: a wrong sha256,
size or agent_md5, or a tag without its files, would ship green and leave every camera unable to update.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
import urllib.request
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


def download(url: str, attempts: int = 4, wait: float = 10.0) -> bytes:
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(url, timeout=60) as answer:
                return answer.read()
        except OSError as error:
            if attempt == attempts:
                raise
            print(f"download failed ({error}), again in {wait * attempt:.0f} s", flush=True)
            time.sleep(wait * attempt)
    raise AssertionError("unreachable")


def published_problems(pins: dict, fetch=download) -> list[str]:
    """What differs between each pin and the firmware release it names (empty = fine)."""
    out = []
    for chip, pin in pins.items():
        url = str(pin.get("url", ""))
        folder, _, name = url.rpartition("/")
        try:
            image = fetch(url)
            # A second camera's manifest has its chip in the name (manifest.<chip>.json): its pin says so.
            manifest = json.loads(fetch(f"{folder}/{pin.get('manifest', 'manifest.json')}"))
            package = manifest["packages"][name]
            published = {"sha256": package["sha256"], "size": package["size"], "agent_md5": manifest["agent_md5"]}
        except (OSError, ValueError, KeyError, TypeError) as error:
            out.append(f"{chip}: the published firmware release could not be read ({url}): {error!r}")
            continue
        real = {"sha256": hashlib.sha256(image).hexdigest(), "size": len(image)}
        for field, value in real.items():
            if pin.get(field) != value:
                out.append(f"{chip}: pin {field} {pin.get(field)} is not the published image's {value}")
            if published[field] != value:
                out.append(f"{chip}: the release's manifest.json {field} {published[field]} is not its own image's")
        if pin.get("agent_md5") != published["agent_md5"]:
            out.append(f"{chip}: pin agent_md5 {pin.get('agent_md5')} is not the image's {published['agent_md5']}")
    return out


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if set(args) - {"--published", "--published-only"}:
        print(__doc__, file=sys.stderr)
        return 2
    sys.path.insert(0, str(ROOT / "src" / "app"))
    import firmware_pin
    import version

    found = []
    if "--published-only" not in args:
        found += problems(version.VERSION, firmware_pin.OWN, AGENT.read_bytes() if AGENT.is_file() else None)
    if args:
        found += published_problems(firmware_pin.OWN)
    for line in found:
        print(f"ERROR: {line}", file=sys.stderr)
    if not found and "--published-only" not in args:
        print(f"firmware pin: Uhiles {version.VERSION}, the image carries this station's agent")
    if not found and args:
        print("firmware pin: sha256, size and agent are those of the published release")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
