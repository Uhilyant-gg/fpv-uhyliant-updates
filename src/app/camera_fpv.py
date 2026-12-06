"""FPV settings «Підготовка камери» puts on the camera (owner, 2026-12-06, option «А»).

The official OpenIPC firmware starts as a surveillance camera (2560x1920 28 fps, slow shutter, telemetry to
OpenIPC, ONVIF, JPEG snapshots, HLS, WebRTC with a public STUN server, a second stream). For a drone the station
sets, over SSH with majestic's own ``cli``:

- the main stream 1280x720 with a full frame every second (the frame rate and bitrate come from the video preset),
  the FPV pipeline on (``fpv.enabled``: majestic's low-latency encoder knobs);
- no slow shutter (motion blur);
- off (owner, 2026-12-06: «так» to the whole list): anonymous telemetry, OpenWall, P2P / NETIP, Telegram, Ntfy, MQTT,
  WebRTC's public STUN server (Cloudflare), ONVIF, JPEG / MJPEG, HLS, the second stream, automatic updates (never a
  reboot in flight), NTP to pool.ntp.org (the station sets the camera's clock itself);
- kept: the watchdog, mDNS (the station finds the camera by it after an address change), ``system.unsafe`` off.

Only the keys this camera's majestic has are touched (``cli -g`` answers for them): another build with other names
is left as it is and the missing names are noted in «Підготовка» for the test day. Never blocks preparation.
"""

from __future__ import annotations

import re

SETTINGS = (
    (".video0.size", "1280x720"),
    (".video0.gopSize", "1"),
    (".fpv.enabled", "true"),
    (".isp.slowShutter", "disabled"),
    (".system.telemetry", "false"),
    (".system.unsafe", "false"),
    (".system.autoUpdate", "false"),
    (".openwall.enabled", "false"),
    (".p2p.enabled", "false"),
    (".netip.enabled", "false"),
    (".telegram.enabled", "false"),
    (".ntfy.enabled", "false"),
    (".mqtt.enabled", "false"),
    (".onvif.enabled", "false"),
    (".jpeg.enabled", "false"),
    (".mjpeg.enabled", "false"),
    (".hls.enabled", "false"),
    (".video1.enabled", "false"),
    (".ntp.enabled", "false"),
    (".mdns.enabled", "true"),
    (".watchdog.enabled", "true"),
)
# WebRTC's STUN server (stun.cloudflare.com by default): removed, never replaced by another public one.
STUN_KEYS = (".webrtc.iceServers", ".webrtc.stunServer", ".webrtc.stun")
RELOAD = "killall -1 majestic 2>/dev/null; true"
_KEY = re.compile(r"^(\.[A-Za-z][A-Za-z0-9]*)+$")
_VALUE = re.compile(r"^[A-Za-z0-9.x:_-]+$")


def _clean(text) -> str:
    return str(text or "").strip().strip('"').strip("'")


def _get(session, key):
    """The value, or None when this majestic has no such key."""
    code, out = session.run(f"cli -g {key} 2>/dev/null")
    value = _clean(out)
    if code != 0 or value in ("", "null"):
        return None
    return value


def apply(session, clock=None) -> dict:
    """Puts SETTINGS on the camera: {'set': keys changed, 'ok': keys already right, 'missing': keys this camera
    does not have, 'failed': keys refused}."""
    out = {"set": [], "ok": [], "missing": [], "failed": []}
    for key, value in SETTINGS:
        if not _KEY.match(key) or not _VALUE.match(value):
            continue
        current = _get(session, key)
        if current is None:
            out["missing"].append(key)
        elif current.lower() == value.lower():
            out["ok"].append(key)
        else:
            code, _ = session.run(f"cli -s {key} {value}")
            out["set" if code == 0 and (_get(session, key) or "").lower() == value.lower() else "failed"].append(key)
    for key in STUN_KEYS:
        current = _get(session, key)
        if current is not None and "stun" in current.lower():
            code, _ = session.run(f"cli -d {key}")
            out["set" if code == 0 and _get(session, key) is None else "failed"].append(key)
    if out["set"]:
        session.run(RELOAD)
    if clock is not None:
        session.run(set_time_command(clock()))
    return out


def set_time_command(epoch: float) -> str:
    """The camera's clock from the station (no NTP to the internet): UTC, busybox date."""
    import time as _time

    stamp = _time.strftime("%Y-%m-%d %H:%M:%S", _time.gmtime(int(epoch)))
    return f'date -u -s "{stamp}" >/dev/null 2>&1; true'


def summary(result: dict) -> dict:
    """What «Підготовка» keeps of it: done (nothing refused) and the names this camera lacked."""
    return {"ok": not result.get("failed"), "missing": list(result.get("missing") or [])}
