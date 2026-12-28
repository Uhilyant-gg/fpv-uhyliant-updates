"""What of this station goes into the cloud account, and how it comes back (owner 2026-12-21, stage 1).

Keys of the records:
- ``account`` — the call sign;
- ``server:<id>`` — a server of the account and the role in it;
- ``file:me:<name>`` — the pilot's settings files (OSD, controller, map marks);
- ``radio:me:<radio>`` — the switch actions and the stick order of one radio, each on its own (radio_records);
- ``file:<id>:<name>``, ``osd:<id>`` — a server's presets, logo, camera sound and the station's OSD;
- ``device:<id>:<camera>`` — a camera of a local server with its video streams and addresses;
- ``secret:…`` — the cameras' passwords, the station's SSH key and flash-mark key (without them another PC cannot
  log into the cameras).

Not carried (this PC's own): the flight controller's port, window layouts and monitors, video folders, and the
group server itself (another PC joins it as a station of the same pilot).

``ui()`` reads what only the screen's thread may (Qt objects); ``gather()`` reads files and the key store in the sync
thread; ``apply()`` runs on the screen's thread while the station is on the home screen.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import app_paths
import key_history
import radio_records
from connection_profiles import ConnectionStore
from controller_serial import radio_name
from json_store import write_text_atomic
from settings_sync import valid_content

PERSONAL = ("osd-presets.json", "controller-profiles.json", "map-marks.json")
SERVER = ("presets.json", "video-presets.json", "camera-audio.json", "osd-logo.json")
# Of a camera's addresses only what a person or the camera's setup chose: the rest is found out again on each PC.
LINK_KEYS = ("static", "starlink", "pushPort", "pushCodec", "starlinkSource", "staticSource", "ours")
DEVICE_KEYS = ("name", "type", "host", "port", "connection", "notes")


def _own_address(links) -> tuple:
    """The keys of a camera's addresses that are this PC's alone: the address the station itself put as «Адреса
    станції» is this PC's own, another PC finds its own."""
    return ("static", "staticSource") if (links or {}).get("staticSource") == "station" else ()


KEYS = {"secret:ssh-key": "station/ssh-key", "secret:flash-key": "station/flash-key"}
# The older keys of every PC of the account, only ever added to (key_history).
OLD_KEYS = {"secret:ssh-old": "station/ssh-key", "secret:flash-old": "station/flash-key"}


class StationData:
    def __init__(self, account, devices, station, passwords, vault, invite=lambda: "", folders=None):
        self.account, self.devices, self.station = account, devices, station
        self.passwords, self.vault, self._invite = passwords, vault, invite
        self.pc_id = ""  # this PC (cloud_runtime sets it)
        self._radios = {}  # the radios' records as the last gather() saw them
        # (server_dir(server_id), personal_dir(person_id)); the station's own by default.
        self._folders = folders or (app_paths.account_data, app_paths.personal_data)

    # --- reading ---------------------------------------------------------------------------------------
    def ui(self) -> dict:
        """What the screen's thread hands to the sync thread."""
        active = self.account.activeId
        entries = self.account.cloud_entries()
        entry = next((e for e in entries if e["id"] == active), None)
        mode = entry.get("mode", "local") if entry else ""
        invite = self._invite() if mode == "owner" else ""
        if invite and (entry.get("server") or {}).get("invite") != invite:
            # Kept with the server: it is said too while the station works on another one.
            self.account.update_server_for(active, invite=invite)
            entries = self.account.cloud_entries()
        return {
            "person": self.account.personId,
            "callsign": self.account.callsign,
            "active": active,
            "mode": "member" if entry and "cloud" in entry else mode,
            "servers": entries,
            "devices": [dict(x) for x in getattr(self.devices, "items", [])],
            "streams": [dict(x) for x in self.devices.exportSnapshot()["streams"]],
            "osd": self.station.exportSettings() if self.station is not None and entry else None,
            # The list of cameras was new, restored or emptied at this start (station_db): see trusted_state.
            "devicesLost": bool(getattr(self.devices, "cloud_unsynced", lambda: False)()),
        }

    def _server_value(self, entry):
        if "cloud" in entry:  # the group server of another PC: said back as it came
            return entry["cloud"]
        mode, server = entry.get("mode", "local"), entry.get("server") or {}
        value = {"mode": mode, "created": int(entry.get("created") or 0)}
        if mode == "member":
            value.update({k: str(server.get(k) or "") for k in ("code", "name", "owner")})
        elif mode == "owner":
            code = str(server.get("invite") or "")
            if not code:
                return None  # the group is not made yet: nothing another PC could join
            value.update(name=str(server.get("name") or ""), host=self.pc_id, code=code)
        return value

    @staticmethod
    def _read(path):
        try:
            return Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    def _read_whole(self, path, name):
        """The file's text, or None when it is missing, unreadable or damaged (cut by a power loss, emptied): a
        damaged settings file is never told to the cloud as this PC's change (audit 2.1.48, S2)."""
        text = self._read(path)
        return text if text is not None and valid_content(name, text) else None

    def trusted_state(self, ui, local, state, observable) -> dict:
        """The sync's memory without what this PC can no longer vouch for (audit 2.1.48, S2).

        The cloud takes «the PC had it and now has not» as the pilot's deletion. That holds only while the local files
        are the ones the last sync saw. Forgotten here, so the cloud's records come back instead of being deleted:
        - every camera of the server, when the database was new, restored from a copy or emptied at this start, or
          when two or more cameras known to the cloud are all gone at once (a file replaced by an empty one);
        - a settings file that was agreed with the cloud and is now missing or damaged."""
        prefix = "device:%s:" % ui["active"]
        known = [k for k, e in state.items() if k.startswith(prefix) and e.get("h")]
        here = [k for k in local if k.startswith(prefix)]
        lost = bool(ui.get("devicesLost")) or (len(known) >= 2 and not here and observable(prefix))
        drop = {k for k in state if k.startswith(prefix)} if lost else set()
        # The radios' records are one file: missing one by one they were only let go (radio_records.MAX_RADIOS).
        files = ("file:",) if any(k.startswith("radio:") for k in local) else ("file:", "radio:")
        drop |= {k for k, e in state.items() if k.startswith(files) and k not in local and e.get("h") and observable(k)}
        return {k: v for k, v in state.items() if k not in drop} if drop else state

    def settled(self, ui) -> None:
        """A sync that began with ``ui`` is saved: the database's «new / restored» mark has been honoured."""
        if ui.get("devicesLost"):
            getattr(self.devices, "cloud_synced", lambda: None)()

    def _device_value(self, item, ui, links) -> dict:
        value = {k: item.get(k) for k in DEVICE_KEYS}
        identity = item.get("openipcIdentity") or {}
        # Only a verified identity comes back from a restore (devices.restoreSnapshot), so only that one is said.
        value["identity"] = dict(identity) if identity.get("verified") else {}
        value["archived"] = bool(item.get("archived"))
        value["streams"] = sorted(
            (dict(s) for s in ui["streams"] if s.get("device_id") == item.get("id")), key=lambda s: str(s.get("id"))
        )
        mine = links.get(item.get("id")) or {}
        value["links"] = {k: mine[k] for k in LINK_KEYS if k in mine and k not in _own_address(mine)}
        return value

    def gather(self, ui) -> dict:
        local = {"account": {"callsign": ui["callsign"]}}
        for entry in ui["servers"]:
            value = self._server_value(entry)
            if value is not None:
                local["server:" + entry["id"]] = value
        personal = self._folders[1](ui["person"])
        for name in PERSONAL:
            text = self._read_whole(personal / name, name)
            if text is not None:
                local["file:me:" + name] = text
        self._radios = radio_records.load(personal / radio_records.FILE)[0]
        for name, record in self._radios.items():
            local["radio:me:" + name] = record
        sid = ui["active"]
        if ui["mode"] in ("local", "owner"):
            folder = self._folders[0](sid)
            for name in SERVER:
                text = self._read_whole(folder / name, name)
                if text is not None:
                    local["file:%s:%s" % (sid, name)] = text
        if ui["osd"] is not None:
            local["osd:" + sid] = ui["osd"]
        if ui["mode"] == "local":
            links = ConnectionStore(self._folders[0](sid) / "connections.json").load()
            for item in ui["devices"]:
                local["device:%s:%s" % (sid, item["id"])] = self._device_value(item, ui, links)
        if self.passwords is not None:
            local.update(self.passwords.cloud_items([x["id"] for x in ui["devices"]]))
        for key, target in KEYS.items():
            try:
                raw = self.vault.get(target)
            except Exception:  # noqa: BLE001 - an unreadable key store: nothing is said about the key
                raw = None
            if raw:
                local[key] = base64.b64encode(bytes(raw)).decode("ascii")
        for key, target in OLD_KEYS.items():
            old = sorted(key_history.old_keys(self.vault, target))
            if old:
                local[key] = base64.b64encode(b"".join(old)).decode("ascii")
        return local

    def observable(self, ui):
        """Which keys this PC can see now (only those can be applied, or deleted by their absence)."""
        sid, mode = ui["active"], ui["mode"]
        cameras = {x["id"] for x in ui["devices"]}
        # A server this PC has but cannot say yet (a group not made yet): neither deleted nor overwritten.
        unready = {e["id"] for e in ui["servers"] if self._server_value(e) is None}

        def check(key: str) -> bool:
            kind, _, rest = key.partition(":")
            if key == "account":
                return True
            if kind == "server":
                return rest not in unready
            if kind == "secret":
                name, _, camera = rest.partition(":")
                return bool(getattr(self.vault, "available", False)) and (name != "camera-on" or camera in cameras)
            scope, _, name = rest.partition(":")
            if kind == "file" and scope == "me":
                return name in PERSONAL
            if kind == "radio":
                return scope == "me" and radio_name(name) is not None
            if kind == "file":
                return scope == sid and mode in ("local", "owner") and name in SERVER
            if kind == "osd":
                return rest == sid and ui["osd"] is not None
            return kind == "device" and scope == sid and mode == "local"

        return check

    # --- writing ---------------------------------------------------------------------------------------
    def apply(self, changes: dict) -> tuple[set, bool]:
        """Put the cloud's values on this PC: (the keys that are now as the cloud says, a restart is needed)."""
        done, restart, devices = set(), False, {}
        person = self.account.personId
        for key, value in sorted(changes.items()):
            kind, _, rest = key.partition(":")
            if kind == "device":
                devices[rest.partition(":")[2]] = (key, value)
                continue
            try:
                if key == "account":
                    before = self.account.callsign
                    ok = self.account.cloud_callsign(str((value or {}).get("callsign") or ""))
                    restart |= ok and before != self.account.callsign
                elif kind == "server":
                    before = self.account.cloud_entries()
                    ok = self._apply_server(rest, value)
                    restart |= ok and before != self.account.cloud_entries()
                elif kind == "file":
                    scope, _, name = rest.partition(":")
                    folder = self._folders[1](person) if scope == "me" else self._folders[0](scope)
                    before = self._read(folder / name)
                    ok = self._apply_file(folder / name, name, value)
                    restart |= ok and before != value
                elif kind == "radio":
                    ok = self._apply_radio(self._folders[1](person), rest.partition(":")[2], value)
                elif kind == "osd":
                    ok = bool(self.station.applySettings(value))
                elif key in KEYS:
                    before = self.vault.get(KEYS[key])
                    ok = self._apply_key(KEYS[key], value)
                    restart |= ok and before != self.vault.get(KEYS[key])
                elif key in OLD_KEYS:
                    raw = base64.b64decode(str(value).encode("ascii"), validate=True)
                    key_history.keep_old(self.vault, OLD_KEYS[key], key_history.split(raw))
                    ok = True
                else:
                    ok = self.passwords is not None and self.passwords.cloud_apply(key, value)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                ok = False
            if ok:
                done.add(key)
        if devices:
            ok, links_changed = self._apply_devices(self.account.activeId, devices)
            if ok:
                done.update(key for key, _ in devices.values())
                restart |= links_changed
        return done, restart

    def _apply_radio(self, folder, name, record) -> bool:
        """Another PC's record of this radio; no restart (controller_actions looks again). One assigned here while the
        cloud was asked is newer than what was compared: it stays, and the next sync says it."""
        path = folder / radio_records.FILE
        if radio_records.load(path)[0].get(name) != self._radios.get(name):
            return False
        return radio_records.put(path, name, record)

    def _apply_file(self, path, name, text) -> bool:
        if not isinstance(text, str) or not valid_content(name, text):
            return False
        old, copy = self._read(path), Path(str(path) + ".before-cloud")
        if old is not None and old != text and not copy.exists():
            write_text_atomic(copy, old)  # what this PC had before the cloud first replaced it
        write_text_atomic(path, text)
        return True

    def _apply_key(self, target, value) -> bool:
        raw = base64.b64decode(str(value).encode("ascii"), validate=True)
        if len(raw) != 32:
            return False
        old = self.vault.get(target)
        if old and bytes(old) != raw:
            key_history.keep_old(self.vault, target, [bytes(old)])  # cameras flashed with it stay reachable
        self.vault.put(target, raw)
        return True

    def _apply_server(self, server_id, value) -> bool:
        if value is None:
            return self.account.cloud_remove(server_id)
        mode = value.get("mode")
        if mode == "owner" and value.get("host") == self.pc_id:
            return True
        entry = {"id": server_id, "mode": mode, "created": int(value.get("created") or 0)}
        if mode in ("member", "owner"):
            entry["mode"] = "member"
            entry["server"] = {k: str(value.get(k) or "") for k in ("code", "name", "owner")}
        if mode == "owner":
            entry["cloud"] = value
        return self.account.cloud_server(entry)

    def _apply_devices(self, server_id, changes) -> tuple[bool, bool]:
        """(applied, the addresses changed: they are read at the start)."""
        try:
            snapshot = self.devices.exportSnapshot()
            ids = set(changes)
            rows = [d for d in snapshot["devices"] if d["id"] not in ids]
            streams = [s for s in snapshot["streams"] if s.get("device_id") not in ids]
            identities = [i for i in snapshot["openipcIdentities"] if i.get("device_id") not in ids]
            archived = [i for i in snapshot.get("archivedDeviceIds", []) if i not in ids]
            path = self._folders[0](server_id) / "connections.json"
            links = ConnectionStore(path).load()
            before = json.dumps(links, sort_keys=True)
            for device_id, (_key, value) in changes.items():
                old = links.get(device_id) or {}
                kept = {k: v for k, v in old.items() if k not in LINK_KEYS or k in _own_address(old)}
                if value is None:
                    links.pop(device_id, None)
                    continue
                rows.append({"id": device_id, **{k: value[k] for k in DEVICE_KEYS}})
                streams += [dict(s, device_id=device_id) for s in value.get("streams") or []]
                if (value.get("identity") or {}).get("verified"):
                    identities.append({**value["identity"], "device_id": device_id})
                if value.get("archived"):
                    archived.append(device_id)
                mine = {**kept, **{k: v for k, v in (value.get("links") or {}).items() if k in LINK_KEYS}}
                if mine:
                    links[device_id] = mine
                else:
                    links.pop(device_id, None)
            snapshot.update(
                devices=rows,
                streams=streams,
                openipcIdentities=identities,
                archivedDeviceIds=archived,
                activeDeviceId="",
            )
            if not self.devices.mergeSnapshot(snapshot):
                return False, False
            if json.dumps(links, sort_keys=True) == before:
                return True, False
            path.parent.mkdir(parents=True, exist_ok=True)
            ConnectionStore(path).save(links)
            return True, True
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return False, False
