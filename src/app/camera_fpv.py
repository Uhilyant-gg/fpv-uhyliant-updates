"""FPV settings «Підготовка камери» puts on the camera (owner, 2026-12-06, option «А»).

The official OpenIPC firmware starts as a surveillance camera (2560x1920 28 fps, slow shutter, telemetry to
OpenIPC, ONVIF, JPEG snapshots, HLS, WebRTC with a public STUN server, a second stream). For a drone the station
sets, over SSH with majestic's own ``cli``:

- the main stream 1280x720 with a full frame every second (the frame rate and bitrate come from the video preset),
  the FPV pipeline on (``fpv.enabled``: majestic's low-latency encoder knobs);
- no slow shutter (motion blur);
- off (owner, 2026-12-06: «так» to the whole list): anonymous telemetry, OpenWall, P2P / NETIP, Telegram, Ntfy, MQTT
  (OpenWall, Telegram, Ntfy and scheduled updates are crontab lines, NTP is /etc/ntp.conf on that firmware),
  WebRTC's public STUN server (Cloudflare), ONVIF, JPEG / MJPEG, HLS, the second stream, automatic updates (never a
  reboot in flight), NTP to pool.ntp.org (the station sets the camera's clock itself);
- kept: the watchdog, mDNS (the station finds the camera by it after an address change), ``system.unsafe`` off.

Only the keys this camera's majestic has are touched: another build with other names is left as it is and the
missing names are noted in «Підготовка» for the test day. Never blocks preparation.

The official firmware keeps in /etc/majestic.yaml only what differs from majestic's defaults (an untouched camera:
an EMPTY file, the owner's SSC30KQ on 2026-12-07), so ``cli -g`` knows nothing of a key at its default. A key ``cli``
does not answer is looked up in majestic's running settings (majestic_config: its API on the camera itself); a key
neither has is missing. A key ``cli -s`` could not write is set through that API.
"""

from __future__ import annotations

import re

import majestic_config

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
# Not majestic's settings on the 2026-12 firmware (found on the owner's camera, 2026-12-06): OpenWall, Telegram, Ntfy
# and the scheduled firmware install are lines in root's crontab; NTP is /etc/ntp.conf (pool.ntp.org).
CRON_PATTERN = "openwall|telegram|ntfy|sysupgrade|upgrade"
OFF_COMMAND = (
    "f=/etc/crontabs/root; if [ -f $f ] && grep -qiE '" + CRON_PATTERN + "' $f; then"
    " grep -viE '" + CRON_PATTERN + "' $f > /tmp/uh.cron; cat /tmp/uh.cron > $f; rm -f /tmp/uh.cron;"
    " killall -HUP crond 2>/dev/null; fi;"
    " [ -f /etc/ntp.conf ] && sed -i 's/^server /#server /' /etc/ntp.conf; killall ntpd 2>/dev/null; true"
)
OFF_CHECK = (
    "grep -ciE '"
    + CRON_PATTERN
    + "' /etc/crontabs/root 2>/dev/null; grep -c '^server ' /etc/ntp.conf 2>/dev/null; true"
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


def _same(a, b) -> bool:
    a, b = str(a or "").strip().lower(), str(b or "").strip().lower()
    if a == b:
        return True
    try:
        return float(a) == float(b)
    except ValueError:
        return False


def _set(session, key, value) -> bool:
    """``cli -s`` (the file majestic reads at its reload), else majestic's own API on the camera; read back."""
    code, _ = session.run(f"cli -s {key} {value}")
    if code == 0 and _same(_get(session, key), value):
        return True
    session.run(majestic_config.set_command(key, value))
    if _same(_get(session, key), value):
        return True
    return _same(majestic_config.value(majestic_config.effective(session, max_age=0), key), value)


def apply(session, clock=None) -> dict:
    """Puts SETTINGS on the camera: {'set': keys changed, 'ok': keys already right, 'missing': keys this camera
    does not have, 'failed': keys refused}."""
    out = {"set": [], "ok": [], "missing": [], "failed": []}
    running = None  # majestic's running settings: asked once, only when cli does not know a key
    for key, value in SETTINGS:
        if not _KEY.match(key) or not _VALUE.match(value):
            continue
        current = _get(session, key)
        if current is None:
            if running is None:
                running = majestic_config.effective(session, max_age=0)
            current = majestic_config.value(running, key)
        if current is None:
            out["missing"].append(key)
        elif _same(current, value):
            out["ok"].append(key)
        else:
            out["set" if _set(session, key, value) else "failed"].append(key)
    # Only what the file holds: majestic's built-in STUN server (none in the file) has nothing to delete here.
    for key in STUN_KEYS:
        current = _get(session, key)
        if current is not None and "stun" in current.lower():
            code, _ = session.run(f"cli -d {key}")
            out["set" if code == 0 and _get(session, key) is None else "failed"].append(key)
    session.run(OFF_COMMAND)
    _, left = session.run(OFF_CHECK)
    if any(x.isdigit() and int(x) > 0 for x in str(left or "").split()):
        out["failed"].append("crontab/ntp")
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
