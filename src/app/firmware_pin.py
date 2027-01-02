"""The one camera firmware build the station installs: Uhiles, our own (owner, 2026-12-06: «оберемо версію, яка нам
підходе і будемо її ставити»; 2026-12-08: only Uhiles, the official OpenIPC firmware is no longer a working firmware,
only something a camera may run before the station flashes Uhiles onto it).

Per chip: the exact release of fpv-uhyliant-firmware, its file and its SHA-256; the file is refused when its SHA-256
differs. Moving to a newer build = a code change here after the virtual camera e2e and a test day on the real camera,
released with the station.

Owner, 2026-12-15: «версії прошивки камери і прошивки станції мають збігатися». From 2.1.25 station X.Y.Z pins Uhiles
X.Y.Z (firmware tag vX.Y.Z, UHYLIANT_VERSION X.Y.Z), and «agent_md5» = the image's /usr/bin/uhagent, which is this
station's own agent build byte for byte (the release refuses anything else: tools/check_release_pin.py).
"""

from __future__ import annotations

import re

# Our own firmware (fpv-uhyliant-firmware, docs/OWN_FIRMWARE_PLAN_UA.md) per chip, from that repository's Releases.
OWN = {
    # v2.1.53 (2026-12-25): a new build, fw 7b085afe: only the agent (fw#94, station 45a94c4a, md5 6bc55d33: «Тримати» up to 600 s,
    # #944; the controllers' failsafe settings are read, for #946).
    # v2.1.52 (2026-12-24): a new build, fw 221aa097: fw#91 (camera 2's bitrate ceiling from the agent, and how much it needs)
    # and fw#93 (the agent of station 0a4ecea1, md5 466e41cb: the camera on the full screen comes first in a shared channel,
    # #930; ArduPilot's two failsafe parameters are read, #934).
    # v2.1.51 (2026-12-24): a new build, fw 23fde7fe: fw#90 (camera 2 slowed to 5 fps at the least, never paused for the link or
    # the processor; only an overheated chip stops it, any USB camera; it goes on by itself after the video program's restart)
    # with the agent of station #923, md5 85c610d2 (camera 2 back faster after an outage).
    # v2.1.50 (2026-12-24): a new build, fw 62532b37: fw#88 (a started USB device is never stopped, lighter watchers, bounded
    # recovery of a deaf USB device, in flight only its own port reset) and fw#89 (no «5 s silent → stop», a quiet device is
    # asked its USB status, gentle picture settings, an end to the search for a device off the bus, a ground-only bounded
    # restart of a hung stream, the table of devices that do not survive a stop). The same agent, md5 72f66105.
    # v2.1.49 (2026-12-23): a new build, fw 11144071: fw#84 (settings never lost by a power cut, boot without waiting for the
    # internet time, «armed» of any station holds restarts and tunnel changes, watchers kept alive), fw#83 (encoder rate window
    # 1 s and a guard against the bitrate collapse, USB camera back after a restart, more MJPG frames) and fw#86 (the agent of
    # station #898, md5 72f66105: no stale frames on a slow controller port).
    # v2.1.48 (2026-12-22): a new build, fw 074af3e2: fw#82 (the camera's hang in flight: the zone window's port never without
    # buffers while it closes) and fw#81 (camera 2: USB cameras with MJPG only, card and USB camera swapped by themselves).
    # Only waybeam and os-release differ from v2.1.47; the same agent, md5 e7278add.
    # v2.1.47 (2026-12-22): a new build, fw 5e50e583: only the agent is new (station #880: after a camera restart in flight
    # the agent the image started takes the controls itself), md5 e7278add (fw#80). Boot scripts and kernel as in v2.1.46.
    # v2.1.46 (2026-12-22): same fw a3ead605 as v2.1.45, retagged so the camera number equals the station's; the same agent,
    # md5 50253184.
    # v2.1.45 (2026-12-22): a new build, fw a3ead605: fw#77 (uhwg: several stations, the camera's cloud pass),
    # fw#78 (camera 2: black edges cut again) and the agent of station #856, #857, #863, md5 50253184.
    # v2.1.44 (2026-12-22): same fw a396864 as v2.1.43, retagged so the camera number equals the station's; agent of
    # e3b83e76 (#770), md5 74aecf4d.
    # v2.1.43 (2026-12-21): same fw a396864 as v2.1.42, retagged so the camera number equals the station's; agent of
    # e3b83e76 (#770), md5 74aecf4d.
    # v2.1.42 (2026-12-21): same fw a396864 as v2.1.41, retagged so the camera number equals the station's; agent of
    # e3b83e76 (#770), md5 74aecf4d.
    # v2.1.41 (2026-12-21): same fw a396864 as v2.1.40, retagged so the camera number equals the station's; agent of
    # e3b83e76 (#770), md5 74aecf4d.
    # v2.1.40 (2026-12-21): same fw a396864 as v2.1.39, retagged so the camera number equals the station's; agent of
    # e3b83e76 (#770), md5 74aecf4d.
    # v2.1.39 (2026-12-20): same fw a396864 as v2.1.38, retagged so the camera number equals the station's; agent of
    # e3b83e76 (#770), md5 74aecf4d.
    # v2.1.38 (2026-12-19): same fw a396864 as v2.1.37, retagged so the camera number equals the station's; agent of
    # e3b83e76 (#770), md5 74aecf4d.
    # v2.1.37 (2026-12-18): fw a396864: the camera rests while the video is paused (fw#75, /api/v1/rest, sensor 10 fps);
    # agent of e3b83e76 (#770), md5 74aecf4d (fw#76).
    # v2.1.36 (2026-12-17): same fw 62d33cb as v2.1.34, retagged so the camera number equals the station's; agent of
    # cad38683 (#732), md5 308fdb9b.
    # v2.1.35 (2026-12-17): same fw 62d33cb as v2.1.34, retagged so the camera number equals the station's; agent of
    # cad38683 (#732), md5 308fdb9b.
    # v2.1.34 (2026-12-17): fw 62d33cb: camera 2 picture controls of the USB device (fw#72), the agent starts itself at
    # camera boot (S97uhagent, fw#74), camera 2 ladder 0,1…6 Мбіт/с + «Авто 1/2» limits (fw#73); agent of cad38683 (#732),
    # md5 308fdb9b.
    # v2.1.33 (2026-12-17): fw 6c869db: camera video paused on the home screen + key frame straight away (fw#70),
    # camera 2 frame time from the USB driver (fw#71); agent of cad38683 (#732), md5 308fdb9b.
    # v2.1.32 (2026-12-16): fw 4a4c439: USB-video PiP removed, separate stream only (fw#67), thermal pause after flight +
    # 87 °C step-down (fw#66), mic gain 0 dB (fw#68), camera 2 ladder presets (fw#65), telemetry first (fw#69); agent of
    # 17141ede (#719), md5 01b8568a.
    # v2.1.31 (2026-12-16): fw 84a0342: thermal PiP corner (fw#62), capture without encoder ROI (fw#63), the second (USB)
    # video as its own H.265 stream on video port + 1 (fw#64); the station agent of 08656827 (#699), md5 1e7423e5.
    # v2.1.30 (2026-12-16): fw 934578f (13e9dcd + agent sync fw#61): thermal PiP 21-25 fps (fw#59), grabber black bands auto-cropped
    # (fw#60); the station agent of 3a2a106 (30 fps while a USB picture is composed, #690), md5 ce6af5c0.
    # v2.1.29 (2026-12-16): fw 4f4733f, the capture-frame ROI aligned (frame bottom <= 704) so the better quality in
    # the frame works, and the «pt» point mode (fw#58); the same agent 4bb2d0f.
    # v2.1.28 (2026-12-16): the same fw commit 2e307ba and agent 4bb2d0f as v2.1.27, the station's number 2.1.28.
    # v2.1.27 (2026-12-16): the tracker uses much less camera CPU (99 % -> ~70 %, frame ~5x/s) (fw#56), the station
    # agent of 4bb2d0f (separate control frame counter, audit pack 1) (fw#57).
    # v2.1.26 (2026-12-15): the camera tracker re-landed (the camera keeps the target itself, the capture hits what was
    # on screen), the station agent of 8685800 (#637, fw#52..#55).
    # v2.1.25 (2026-12-15): the first Uhiles with the station's number; the station agent of d93e7c0 (camera «Авто»
    # steps down without the station's data, 3-position target switch), audit pack 2 (heat easing, «Втрачено» wipes keys,
    # SSH only from LAN and the tunnel, hardened agent) (fw#49, #50, #51).
    # v0.2.23 (2026-12-15): the image carries the station's own agent byte for byte (AGENT_COMMIT 8438899, CI checks it),
    # uhwbwatch restarts Waybeam when it lives but its encoder gives 0 frames for 8 s, the camera's black box keeps its
    # numbers (temperature, load, frames, bitrate) on flash across a watchdog reset, time from power to the first frame
    # (fw#48).
    # v0.2.22 (2026-12-11): uhwg finds the PC faster after either end changed network (lost in 2 s, the rendezvous
    # every second, the hub's IPv6 first, its record sent over IPv4), uhguard 15 min again (v0.2.21, fw#46), and the
    # hub's Cloudflare TURN relay as the last address when both ends are behind carrier NAT (fw#47).
    # v0.2.20 (2026-12-10): uhguard renews DHCP at 90 s and reboots at 180 s without a station (never armed or in an
    # update), the boot reason names a planned reboot (not «power-on»), an «alive» pulse in the flash log (fw#44, #45).
    # v0.2.18 (2026-12-10): «Зона» drawn several times cheaper (same pixels), settings written to flash only after
    # 1.5 s without a change (fw#43).
    # v0.2.17 (2026-12-10): «Зона» = one camera window only while a target is picked, flush in one of 4 corners, never
    # moves by itself; refreshed every frame, RGB565 dithering, roiOn in the status (fw#42).
    # v0.2.16 (2026-12-10): «Зона» window shows the picture (GetBuf's own mapping, canvas always given back), a resize
    # applied after 0.6 s of calm (no MMU faults), uhwbwatch restarts a dead Waybeam (1/2/5 s, then every 10 s) (fw#41).
    # v0.2.15 (2026-12-10): Opus DTX — a camera without a microphone sends ≈1.6 kbit/s of sound instead of 19–43, real
    # sound back at once (fw#39); the station's agent of 2.1.9 (CRSF RC output, rc= port kept in the quick scan) (fw#40).
    # v0.2.14 (2026-12-10): the camera finds its FC by itself at boot (S00uhfc, uhagent --scan-fc, #36), the kernel's
    # ms_uart no longer hangs on an open under a data stream (#37), the sensor always at the mode's full rate (#35),
    # the zone window cut from the full sensor (#33), the station's agent of 2.1.5.
    # v0.2.13 (2026-12-10): «Ніч» = real black-and-white (ISP colour-to-grey, #30), video over WireGuard reaches the PC
    # (whole packet inside the tunnel, a PC on the same LAN directly, #31), FC UARTs at 115200 from boot and held open
    # (S00uhuart, #32), the station's agent of 2.1.4.
    # v0.2.12 (2026-12-10): v0.2.11 + the station's agent of d00e078 (the picture size is written only when known and
    # different, so Waybeam is never restarted in a loop; max QP 48 at «Мінімум», the driver's CBR range).
    # v0.2.11 (2026-12-09): v0.2.10 + Waybeam's bitrate floor 64 kbit/s instead of 1000 (firmware #27; back to 1000 by
    # itself when the encoder refuses), the last boot's log copied every 10 s during the first 3 minutes (firmware #26),
    # Waybeam's settings of a new image applied after an update (firmware #24), the station's agent of aa7897b (presets
    # down to 100 kbit/s · 10 fps, bitrate and fps tied, max QP 51 below 512 kbit/s, FC port read in batches).
    # v0.2.10 (2026-12-09; v0.2.9 was built with the old number 0.2.8): v0.2.8 + a network watchdog (uhnetwatch: network
    # dead 1 min → restarted, 2 min → reboot; never during an update or while armed), the last 3 boots' logs kept, a
    # MAC from the chip's serial when U-Boot has none (uhmac, firmware #21), the station's agent with presets on the
    # camera (#457, firmware #22).
    # v0.2.8 (2026-12-09): v0.2.7 + night mode from the camera's own IR-cut pins (uhircut, firmware #17), picture
    # settings for the station (/api/v1/picture: brightness, contrast, saturation, 3DNR, WDR, firmware #18), the
    # camera's microphone as Opus in the video stream (firmware #19) and a full-quality snapshot (firmware #20).
    # v0.2.7 (2026-12-08): v0.2.6 + the camera's cable moved to another router without a power cycle: uhwg watch sees
    # the cable come back, asks DHCP again, publishes the new address in uh-meet at once (firmware #16).
    # v0.2.6 (2026-12-08): v0.2.5 + uhwg finds the PC again within 10 s after it changed network (heartbeat, firmware
    # #14) + IPv6 on the camera (kernel module, Waybeam's video to udp://[v6]:port, firmware #15).
    # v0.2.5 «Uhiles» (2026-12-08): v0.2.4 under our firmware's name (owner: «Uhiles»: os-release NAME/PRETTY_NAME,
    # login banner, package uhiles.<chip>-nor-split.tgz; BUILD_OPTION uhyliant and UHYLIANT_VERSION kept). v0.2.4 =
    # v0.2.0 (IR-cut through the agent, picture-in-picture with a USB camera, WireGuard) + a log kept over a restart
    # (pstore/ramoops), a watchdog (v0.2.1) + AE anti-flicker at 50 Hz (GET /api/v1/flicker?hz=off|50|60 on the
    # camera, v0.2.2) + intra refresh in place of a full frame every second (resilience «uhyliant», v0.2.3) + the
    # uh-meet rendezvous in uhwg and the agent of 952ce42 (protocol v5: the flight controller's data through the
    # agent); a test image, NOT verified on a real camera yet (test day).
    "ssc30kq": {
        "platform": "ssc30kq",
        "sensor": "imx335",
        "variant": "uhyliant",
        "channel": "pinned",
        "build": "v2.1.54-rc3",
        "version": "2.1.54-rc3",
        "url": "https://github.com/Uhilyant-gg/fpv-uhyliant-firmware/releases/download/v2.1.54-rc3/"
        "uhiles.ssc30kq-nor-split.tgz",
        "sha256": "dfcc0a39118ea851e87cc67aed546a0191bbc40aab402d59e5b4468e499824a6",
        "size": 7196463,
        "agent_md5": "9c5578450a2db17126ab23429949e320",
    },
}
OWN_RELEASES = "/Uhilyant-gg/fpv-uhyliant-firmware/releases/download/"
# «Повернути стандартну прошивку» (owner, 2026-12-21): the official OpenIPC build a camera of ours goes back to, per chip,
# from OpenIPC's own release, refused when its SHA-256 differs. Never put on a camera by the station otherwise. The
# build the owner's SSC30KQ came back with from «Прошивка з нуля» (2026-12-06); it has no factory password: a person
# sets root's password on the camera's own page at the first visit. «mirror» = the same file in our releases repository
# (fpv-uhyliant-releases, a pre-release per stock build), tried first; OpenIPC's own «url» only when ours is unreachable;
# the SHA-256 is checked whichever one gave it.
STOCK = {
    "ssc30kq": {
        "platform": "ssc30kq",
        "variant": "lite",
        "build": "nightly-20261205-2ec49d0",
        "version": "2.6.12.05",
        "mirror": "https://github.com/Uhilyant-gg/fpv-uhyliant-releases/releases/download/"
        "stock-ssc30kq-nightly-20261205-2ec49d0/openipc.ssc30kq-nor-lite-split.tgz",
        "url": "https://github.com/OpenIPC/firmware/releases/download/nightly-20261205-2ec49d0/"
        "openipc.ssc30kq-nor-lite-split.tgz",
        "sha256": "c8a047adf3a686f311c4ade1b5d4fee36978867e6d364eb5a274914809cc25df",
        "size": 8055478,
    },
}
STOCK_RELEASES = "/OpenIPC/firmware/releases/download/"
STOCK_MIRROR = "/Uhilyant-gg/fpv-uhyliant-releases/releases/download/stock-"
# What the operator sees for our image (owner, 2026-12-08: «Uhiles»); the camera still marks it BUILD_OPTION=uhyliant.
OWN_NAME = "Uhiles"
# The virtual camera's image of ours (tools/virtual_camera, «our firmware» mode): only from a virtual camera too.
VIRTUAL_OWN = {"version": "0.1-virtual"}
# Saved in «Підготовка» (prepared["fw"]): a station with another pin checks every camera again.
TAG = ",".join(sorted(f"{chip}:{pin['version']}-{pin['variant']}" for chip, pin in OWN.items()))
RELEASE_COMMAND = "cat /etc/os-release 2>/dev/null"


def stock(platform) -> dict | None:
    """The official OpenIPC build of this chip a camera goes back to (a copy), or None (only by wire then)."""
    pin = STOCK.get(str(platform or "").strip().lower())
    return dict(pin) if pin else None


def own(platform) -> dict | None:
    """Our pinned image of this chip (a copy), or None."""
    pin = OWN.get(str(platform or "").strip().lower())
    return dict(pin) if pin else None


# The same for a look that changes what is known already: an answer cut off on a weak link has no last line.
RELEASE_END = "uh_release_end"
RELEASE_WHOLE = f"{RELEASE_COMMAND} && echo && echo {RELEASE_END}"


def whole_release(code, text) -> str:
    """RELEASE_WHOLE's answer → /etc/os-release, "" when it did not come whole."""
    lines = str(text or "").strip().splitlines()
    return "\n".join(lines[:-1]).strip() if code == 0 and lines and lines[-1].strip() == RELEASE_END else ""


def parse_release(text) -> dict:
    """/etc/os-release as {KEY: value} (quotes removed)."""
    out = {}
    for line in str(text or "").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key:
            out[key.strip().upper()] = value.strip().strip('"').strip("'")
    return out


def release_ok(text, virtual=False) -> bool:
    """Whether the camera's /etc/os-release is a build the station accepts (owner, 2026-12-06: «завжди ставиться наша
    перевірена версія, інші не приймаються»): the exact version of a pinned image of ours (UHYLIANT_VERSION), or the
    virtual camera's own one when it is one. Anything else (the official OpenIPC firmware too) is flashed with Uhiles."""
    values = parse_release(text)
    if values.get("BUILD_OPTION", "").lower() != "uhyliant":
        return False
    own = list(OWN.values()) + ([VIRTUAL_OWN] if virtual else [])
    return any(values.get("UHYLIANT_VERSION") == pin["version"] for pin in own)


def _numbers(version) -> tuple | None:
    """The leading «1.2.3» of a version text as numbers (``0.2.0-a1261e7`` → (0, 2, 0)), or None."""
    found = re.match(r"\s*v?(\d+(?:\.\d+)*)", str(version or ""))
    return tuple(int(x) for x in found.group(1).split(".")) if found else None


def _order(version) -> tuple | None:
    """What two versions are compared by: the numbers, then a trial build «-rcN» before the release of the same number
    (2.1.54-rc1 < 2.1.54-rc2 < 2.1.54), or None. A camera left on a trial build is offered the release."""
    numbers = _numbers(version)
    if numbers is None:
        return None
    trial = re.search(r"-rc(\d+)$", str(version).strip())
    return numbers, int(trial.group(1)) if trial else float("inf")


def words(version) -> str:
    """A version as the pilot reads it: «2.1.54», a trial build «2.1.54-rc2»; "" when it has no number."""
    order = _order(version)
    if order is None:
        return ""
    numbers, trial = order
    return ".".join(map(str, numbers)) + ("" if trial == float("inf") else f"-rc{trial}")


def update_for(text, virtual=False) -> dict | None:
    """A camera on an OLDER Uhiles than the pinned one (owner, 2026-12-07 «Б»: it stays on the home screen with «Є нова
    прошивка · Оновити»): {family: "uhyliant", from, to, label}; None for the pinned build itself, another firmware or
    a NEWER Uhiles (newer_for: «оновіть станцію»)."""
    values = parse_release(text)
    if values.get("BUILD_OPTION", "").lower() != "uhyliant" or release_ok(text, virtual=virtual):
        return None
    version = values.get("UHYLIANT_VERSION", "")
    have = _order(version)
    for pin in ([VIRTUAL_OWN] if virtual else []) + list(OWN.values()):
        want = _order(pin["version"])
        if have is None or want is None:
            continue
        if have < want:
            name = OWN_NAME + " v" + words(pin["version"])
            return {"family": "uhyliant", "from": version, "to": pin["version"], "label": name}
        return None  # the first pin decides: the same or a newer build is not an update
    return None


def newer_for(text, virtual=False) -> dict | None:
    """A camera on a NEWER Uhiles than this station pins (another station of the group updated it, or this station was
    put back to an older release): {family: "uhyliant", version, label}. It is our firmware, only newer than the station
    knows: the station says «оновіть станцію» and never offers to flash it from scratch (audit 2.1.37). None for the
    pinned build, an older one (update_for), an unreadable version or another firmware."""
    values = parse_release(text)
    if values.get("BUILD_OPTION", "").lower() != "uhyliant" or release_ok(text, virtual=virtual):
        return None
    have = _order(values.get("UHYLIANT_VERSION", ""))
    wants = [_order(pin["version"]) for pin in ([VIRTUAL_OWN] if virtual else []) + list(OWN.values())]
    wants = [want for want in wants if want is not None]
    if have is None or not wants or have <= wants[0]:  # the first pin decides, as in update_for
        return None
    version = words(values.get("UHYLIANT_VERSION", ""))
    return {"family": "uhyliant", "version": version, "label": OWN_NAME + " v" + version}
