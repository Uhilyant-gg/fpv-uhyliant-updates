"""«Втрачено» (owner, 2026-12-05): a drone with its camera is lost — one press with a confirmation on the flight
screen, the station does the rest by itself.

1. the controls over IP stop at once (nothing more is sent to the drone);
2. the drone's last known position (MGRS, how many seconds old) is noted;
3. the camera goes to the archive with the reason «втрачено», who pressed, on which PC and when; the other
   stations of the group see the same (the archive info travels with the camera's record);
4. its access is closed: the camera's key comes off the group's WireGuard hub and the station stops listening on its video port (the router is not touched, owner 2026-12-05: nothing reaches the station through
   that port any more); the station no longer connects to it (archived cameras are never checked or logged into);
   our firmware still on line (audit 2026-12-15, №4): its WireGuard key and uh-meet token are wiped on it first
   (whoever finds it cannot pass for it before the hub; the link it answers over may be that very tunnel, so this
   comes before the hub forgets it), the tunnel goes down 2 s later on the camera itself;
5. a camera taken back from the archive is asked about first (it may have been changed: reflash it).

Nothing here waits on the GUI thread: the network steps run in a thread and are added to the archive card.
"""

from __future__ import annotations

import secrets
import threading
import time

from PySide6.QtCore import Property, QObject, Signal, Slot

import firmware_pin
import mgrs
from camera_copies import OWN_TOOL, UPDATING

# The camera's own secrets of the group's network: its WireGuard key, the rendezvous token, the hub's config. A new key is
# made at the camera's next start (S02uhfirstboot): unknown to every hub.
# The station reports when a wipe did not succeed: the camera writes its answers to WIPE_LOG.
OWN_WG = "/usr/bin/uhwg"
WIPE_LOG = "/tmp/uh-wipe"
WIPE_KEYS = "/etc/uhyliant/wg.key /etc/uhyliant/meet.token /etc/uhyliant/wg.conf"
WIPE_S = 90.0
WIPE_POLL_S = 1.0


def wipe_command(log: str) -> str:
    left = f"ls {WIPE_KEYS} 2>/dev/null | grep -q ."
    return (
        f"rm -f {WIPE_LOG}.*; ( uh_r=0; ! {UPDATING} || uh_r=5; "
        f"[ $uh_r = 5 ] || [ ! -x {OWN_TOOL} ] || {{ {OWN_TOOL} forget now >/dev/null 2>&1; uh_r=$?; }}; "
        f"[ $uh_r != 5 ] || {{ echo done=5 >>{log}; exit; }}; "
        f"rm -f {WIPE_KEYS}; sync; if [ $uh_r != 0 ] || {left}; then uh_r=4; echo key=stays; else echo key=gone; fi >>{log}; "
        f"sleep 5; uh_c=0; if [ -x {OWN_WG} ]; then {OWN_WG} clear >/dev/null 2>&1; uh_c=$?; "
        f"elif {firmware_pin.RELEASE_COMMAND} | grep -q ^UHYLIANT_VERSION; then uh_c=4; fi; "
        f"! {left} || uh_r=4; [ $uh_r != 0 ] || case $uh_c in 0|5) uh_r=$uh_c;; *) uh_r=4;; esac; "
        f"echo done=$uh_r >>{log} ) </dev/null >/dev/null 2>&1 & true"
    )


def wipe_verdict(said) -> str:
    """WIPE_TEXT's word for what the camera wrote to its WIPE_LOG."""
    words = dict(line.split("=", 1) for line in str(said or "").split() if "=" in line)
    if "done" in words:
        return {"0": "wiped", "5": "busy"}.get(words["done"], "stays")
    return {"gone": "unsure", "stays": "stays"}.get(words.get("key", ""), "unknown")


# «не вдалося» in the text = the archive card offers to try again.
WIPE_TEXT = {
    "wiped": "ключ WireGuard на камері стерто",
    "unsure": "ключ WireGuard на камері стерто, решту камера не підтвердила",
    "stays": "не вдалося стерти з камери все, спробуйте ще раз",
    "busy": "не вдалося стерти ключ: камера саме оновлює або перевіряє прошивку, спробуйте ще раз за кілька хвилин",
    "unknown": "камера замовкла, не вдалося дізнатися, чи стерто ключ на ній",
    "unreachable": "камера не відповіла — ключ на ній не стерто",
}

ACCESS_TEXT = {
    "closed": "доступ закрито",
    "failed": "доступ закрити не вдалося — спробуйте ще раз з архіву",
    "no-group": "камера не була в мережі групи",
    "pending": "закриваю доступ…",
}


def position_of(track, telemetry) -> dict:
    """The drone's last known position: the station's own track first, then the flight controller's numbers."""
    try:
        if track is not None and track.hasPosition:
            lat, lon, age = float(track.latitude), float(track.longitude), int(track.lostSeconds or 0)
            return {"lat": round(lat, 6), "lon": round(lon, 6), "mgrs": mgrs.to_mgrs(lat, lon), "ageS": age}
    except (AttributeError, TypeError, ValueError):
        pass
    tel = getattr(telemetry, "telemetry", None) or {}
    try:
        lat, lon = float(tel["latitude"]), float(tel["longitude"])
    except (KeyError, TypeError, ValueError):
        return {}
    if lat == 0 and lon == 0:
        return {}
    return {"lat": round(lat, 6), "lon": round(lon, 6), "mgrs": mgrs.to_mgrs(lat, lon)}


def access_text(info: dict) -> str:
    """One line for the archive card about the camera's access after «Втрачено»."""
    parts = []
    access = info.get("access")
    if access in ACCESS_TEXT:
        parts.append(ACCESS_TEXT[access])
    if info.get("wipe") in WIPE_TEXT:
        parts.append(WIPE_TEXT[info["wipe"]])
    return " · ".join(parts)


class CameraLost(QObject):
    changed = Signal()
    _closed = Signal(str, str)

    def __init__(
        self,
        devices,
        connections,
        group,
        agent,
        track,
        telemetry,
        run_async=True,
        passwords=None,
        recheck=None,
        wireguard=None,
        shell=None,
        host_for=None,
        sleep=time.sleep,
        clock=time.monotonic,
    ):
        super().__init__()
        # A login to the camera (our firmware: the station's key) and where it answers: the wipe on the camera.
        self._shell, self._host_for = shell, host_for
        self._sleep, self._clock = sleep, clock
        self._devices, self._connections, self._group = devices, connections, group
        # The cameras' hidden passwords (camera_passwords, one per camera): the lost camera's own changes at once.
        self._passwords, self._recheck = passwords, recheck
        self._agent, self._track, self._telemetry = agent, track, telemetry
        self._run_async = run_async
        self._wireguard = wireguard  # our firmware: the camera's key comes off the group's WireGuard hub
        self._message = ""
        # «Втрачено» is pressed in «Підсумок польоту» (owner, 2026-12-08), after the flight screen has closed and the
        # track was cleared: the last position seen in the flight is kept here, per camera.
        self._last_seen = {}
        self._closed.connect(self._close_done)
        self.watch(track)

    def watch(self, track):
        """Follow the flight track: its last position is kept for the camera that flew."""
        self._track = track
        changed = getattr(track, "changed", None)
        if changed is not None and hasattr(changed, "connect"):
            changed.connect(self._remember)

    def _remember(self):
        device_id = getattr(self._devices, "activeId", "") or ""
        position = position_of(self._track, None)
        if device_id and position:
            self._last_seen[device_id] = position

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Slot(str, result=bool)
    def markLost(self, device_id):
        """The pilot confirmed «Втрачено» for this camera."""
        item = next((x for x in self._devices.items if x.get("id") == device_id), None)
        if item is None or item.get("archived"):
            return False
        if self._agent is not None and getattr(self._agent, "_device", "") in ("", device_id):
            self._agent.lost()
        # The track now, else the last one seen in this camera's flight, else the flight controller's numbers.
        position = (
            position_of(self._track, None) or self._last_seen.get(device_id) or position_of(None, self._telemetry)
        )
        details = {"access": "pending"}
        if position:
            details["position"] = position
        if not self._devices.archive(device_id, "lost", details):
            return False
        name = item.get("displayName") or item.get("name") or "камера"
        self._message = f"«{name}» в архіві як втрачена. Закриваю їй доступ…"
        self.changed.emit()
        self._close_access(device_id)
        self._new_password(device_id)
        return True

    def _new_password(self, device_id):
        """Only the lost camera knew its own password: a new one for it now (in a group the group's server makes it);
        the other cameras keep theirs. Taken back from the archive, the camera gets the new one on the ground."""
        if self._passwords is None:
            return

        def work():
            try:
                self._passwords.rotate_camera(device_id)
            except Exception:  # noqa: BLE001 - its old password is noted as lost anyway; nothing else depends on it
                pass

        if self._run_async:
            threading.Thread(target=work, name="camera-lost-password", daemon=True).start()
        else:
            work()

    @Slot(str)
    def closeAccess(self, device_id):
        """From the archive card: try closing the access once more."""
        closed = self._archive(device_id).get("access") == "closed"
        self._devices.update_archive_info(device_id, access="pending")
        self._close_access(device_id, closed)

    def _close_access(self, device_id, closed=False):
        """closed: the hub forgot the camera at an earlier try, only the wipe is asked for again."""
        # The station stops listening for this camera's video at once.
        if self._connections is not None:
            self._connections.forget_push_port(device_id)

        def work():
            wg = "no-group"
            wipe = self._wipe(device_id)
            try:
                direct = getattr(self._wireguard, "direct_of", lambda _id: "")
                if self._wireguard is not None and self._wireguard.address_of(device_id):
                    wg = "closed" if self._wireguard.remove(device_id) else "failed"
                elif self._wireguard is not None and direct(device_id):
                    self._wireguard.remove(device_id)  # only this station's own peer: it goes with the camera
                    wg = "closed"
                elif self._ours(device_id) and hasattr(self._group, "remove_camera_wireguard"):
                    wg = self._group.remove_camera_wireguard(device_id)  # a member: the hub is the server's PC
            except Exception:  # noqa: BLE001 - said on the archive card, tried again from there
                wg = "failed"
            if closed and wg == "no-group":
                wg = "closed"
            self._closed.emit(device_id, wg + ("|" + wipe if wipe else ""))

        if self._run_async:
            threading.Thread(target=work, name="camera-lost", daemon=True).start()
        else:
            work()

    def _wipe(self, device_id) -> str:
        """Our firmware still on line: its WireGuard key and token wiped there. "" when not tried (not ours, no login)."""
        if self._shell is None or self._host_for is None or not self._ours(device_id):
            return ""
        try:
            host = self._host_for(device_id)
        except Exception:  # noqa: BLE001
            host = ""
        if not host:
            return "unreachable"
        log, started, said = f"{WIPE_LOG}.{secrets.token_hex(4)}", False, ""
        until = self._clock() + WIPE_S
        for _ in range(2):  # the link lost before a word: one more login
            try:
                with self._shell(host) as session:
                    if not started:
                        started = True  # the answer to it may be lost
                        session.run(wipe_command(log))
                    while "done=" not in said and self._clock() < until:
                        self._sleep(WIPE_POLL_S)
                        said = session.run(f"cat {log} 2>/dev/null")[1] or said
                    if said and "done=" not in said:
                        return "stays"  # it answers, and the wipe never came to its end
            except Exception:  # noqa: BLE001 - lost, off, out of reach: the hub forgets it anyway
                pass
            if said or not started:
                break
        return wipe_verdict(said) if started else "unreachable"

    def _ours(self, device_id) -> bool:
        item = next((x for x in self._devices.items if x.get("id") == device_id), {})
        return bool(((item.get("openipcIdentity") or {}).get("prepared") or {}).get("ours"))

    def _archive(self, device_id):
        item = next((x for x in self._devices.items if x.get("id") == device_id), {})
        return item.get("archiveInfo") or {}

    def _close_done(self, device_id, access):
        access, _, wipe = str(access).partition("|")
        if wipe:
            self._devices.update_archive_info(device_id, access=access, wipe=wipe)
        else:
            self._devices.update_archive_info(device_id, access=access)
        self._message = "Камеру перенесено в архів як втрачену: " + access_text(dict(self._archive(device_id)))
        self.changed.emit()

    @Slot(str, result=str)
    def accessText(self, device_id):
        return access_text(self._archive(device_id))
