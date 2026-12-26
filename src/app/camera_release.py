"""«Повернути стандартну прошивку» frees the camera in the cloud too (owner 2026-12-22).

A camera belongs to ONE cloud account and is in at most one group (tools/meet_worker/group.js). Once the stock firmware
is really on it (camera_reflash, never on a failure or a cancel), the station asks the cloud to let it go: out of its
group and no longer this account's, so whoever gets the camera next can add it. Only the camera's own account can do
it; a group's owner, admin or pilot who does not own it is told plainly that the owner must free it.

No internet or no sign-in at that moment: the release waits here (camera-release.json in the station data, across restarts)
and is sent at the next sign-in or start. The same account putting Uhiles back on the camera before then drops it.
The licence binding never changes here (licences.py).
"""

import re
import threading

import cloud_api
from json_store import read_json_dict, write_json_atomic
from licences import camera_hashes

TEXT = {
    "not-owner": "У хмарі камера лишається за її власником (акаунт, що додав її в групу): звільнити її для іншого "
    "може лише він, зі своєї станції.",
    "before": "Камеру в хмарі додав інший акаунт{who}: після повернення прошивки вона лишиться за ним, звільнити її для "
    "іншого може лише він.",
    # The owner's own camera: true with no internet too (the release waits and is sent by itself).
    "leaves": "У хмарі камера вийде з групи й звільниться для нового власника (без інтернету — щойно він з’явиться).",
    "frees": "У хмарі камера звільниться для нового власника (без інтернету — щойно він з’явиться).",
}
MAX_PENDING = 100


def account_of(session) -> str:
    """The account id of a cloud session (its token is «<account>.<secret>»)."""
    token = str(getattr(session, "token", "") or "")
    return token.split(".", 1)[0] if "." in token else ""


class ReleaseClient(cloud_api.CloudClient):
    station = None  # () -> «<node>.<this PC's mailbox secret>»: which PC of the account asks (cloud_groups.GroupClient)

    def release(self, session, hashes) -> dict:
        try:
            said = str(self.station() or "") if callable(self.station) else ""
        except Exception:  # noqa: BLE001 - no key store: asked as the account alone
            said = ""
        headers = {"X-Uh-Station": said} if re.fullmatch(r"[0-9a-f]{10}\.[\x21-\x7e]{20,200}", said) else None
        return self._call("POST", "/v1/group/release", {"cameras": list(hashes)[:8]}, session.token, headers=headers)


class CameraRelease:
    def __init__(self, url, session, devices, path, group=lambda: {}, client=None, proof=None):
        """session(): the signed-in cloud_api.Session or None; group(): the cloud group's last view (cloud_groups);
        proof(): which PC of the account this is, as the group's own calls say it."""
        self._client = client or (ReleaseClient(url) if url else None)
        if proof is not None and isinstance(self._client, ReleaseClient):
            self._client.station = proof
        self._session_of, self._devices, self._path, self._group = session, devices, path, group
        self.cameras = None  # cloud_cameras.CloudCameras: which cameras this station has in the group (set by main)
        self._lock = threading.Lock()
        self._pending = [p for p in (read_json_dict(path).get("pending") or []) if isinstance(p, dict)]

    def _session(self):
        try:
            return self._session_of() if self._client is not None else None
        except Exception:  # noqa: BLE001 - no key store: signed out
            return None

    def _hashes(self, device_id, macs=(), chip="") -> list:
        item = next((x for x in getattr(self._devices, "items", []) if x.get("id") == device_id), {}) or {}
        return camera_hashes(item, macs, chip)[:8]

    def _save(self):
        try:
            write_json_atomic(self._path, {"pending": self._pending})
        except OSError:
            pass

    def _keep(self, hashes, account):
        with self._lock:
            self._pending = [p for p in self._pending if not set(p.get("hashes") or []) & set(hashes)]
            self._pending = (self._pending + [{"hashes": list(hashes), "account": account}])[-MAX_PENDING:]
            self._save()

    def _drop(self, hashes):
        with self._lock:
            kept = [p for p in self._pending if not set(p.get("hashes") or []) & set(hashes)]
            if len(kept) != len(self._pending):
                self._pending = kept
                self._save()

    def pending(self) -> list:
        with self._lock:
            return [dict(p) for p in self._pending]

    def waiting(self) -> set:
        """The keys of the cameras still to be freed: they are not put back into a group meanwhile."""
        return {h for p in self.pending() for h in p.get("hashes") or []}

    # --- the flash thread -------------------------------------------------------------------------------------
    def stock_written(self, device_id="", macs=(), chip="") -> str:
        """The stock firmware is on the camera (a flash thread; blocks for one call at most). "" or a line for the
        result: the camera stays its owner's in the cloud."""
        if self.cameras is not None:
            self.cameras.stock_written(device_id)
        hashes = self._hashes(device_id, macs, chip)
        if not hashes or self._client is None:
            return ""
        session = self._session()
        if session is None:
            self._keep(hashes, "")
            return ""
        return self._send(session, hashes)

    def uhiles_written(self, device_id="", macs=(), chip=""):
        """Uhiles is going back on the camera from this station: a release still waiting for it is dropped (the
        same account keeps its camera; another account's release waits for that account)."""
        hashes = self._hashes(device_id, macs, chip)
        mine = account_of(self._session())
        with self._lock:
            kept = [
                p
                for p in self._pending
                if not (set(p.get("hashes") or []) & set(hashes) and p.get("account") in ("", mine))
            ]
            if len(kept) != len(self._pending):
                self._pending = kept
                self._save()

    def _send(self, session, hashes) -> str:
        try:
            self._client.release(session, hashes)
        except cloud_api.CloudError as error:
            if error.code == "owned":
                self._drop(hashes)  # never this account's: nothing more this station can do
                return TEXT["not-owner"]
            if error.code == "bad request":
                self._drop(hashes)
                return ""
            self._keep(hashes, account_of(session))  # offline, signed out, the cloud busy: later
            return ""
        except Exception:  # noqa: BLE001 - no answer: later
            self._keep(hashes, account_of(session))
            return ""
        self._drop(hashes)
        return ""

    def flush(self):
        """The releases still waiting, sent with the account signed in now (its own and those made signed out).
        Blocks: run it off the screen's thread."""
        session = self._session()
        if session is None:
            return
        mine = account_of(session)
        for entry in self.pending():
            if entry.get("account") in ("", mine):
                self._send(session, entry.get("hashes") or [])

    def flush_later(self):
        if self._session() is not None and self.pending():
            threading.Thread(target=self.flush, name="camera-release", daemon=True).start()

    # --- the confirmation dialog -------------------------------------------------------------------------------
    def note_for(self, device_id) -> str:
        """What the cloud does with this camera after «Повернути стандартну прошивку?»: a line for the confirmation, ''
        when the cloud does not know the camera (nothing is promised then)."""
        device_id = str(device_id or "")
        hashes = set(self._hashes(device_id))
        try:
            group = self._group() or {}
        except Exception:  # noqa: BLE001 - no group view
            group = {}
        # The group's own word on who «me» is: right also while this PC is signed out.
        mine = group.get("me") or account_of(self._session())
        for camera in group.get("cameras") or []:
            if camera.get("id") in hashes and camera.get("owner"):
                if camera["owner"] == mine:
                    return TEXT["leaves"]
                who = next(
                    (m.get("callsign") for m in group.get("members") or [] if m.get("id") == camera["owner"]), ""
                )
                return TEXT["before"].format(who=" (" + str(who) + ")" if who else "")
        state = self.cameras.state_of(device_id) if self.cameras is not None else ""
        if state == "owned":
            return TEXT["before"].format(who="")
        if state in ("in", "in group"):
            return TEXT["leaves"]
        return TEXT["frees"] if state in ("out", "full") else ""
