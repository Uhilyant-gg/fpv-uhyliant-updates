import ipaddress
import threading
import time
from PySide6.QtCore import Property, QThread, Signal, Slot
import found_rows
from devices import Devices as LegacyDevices, interfaces
from camera_onboarding import camera_onboarding
from connections_runtime import in_tunnel
from camera_identity import chip_of, known_macs, match_saved, normalize_chip
from openipc_device import normalize_openipc_identity
from route_discovery import (
    alive_hosts,
    attach_macs,
    discover_targets,
    fingerprint,
    plan_search,
    still_there,
    system_routes,
    wide_note,
)

DISCOVERY_ERROR_MESSAGE = "Не вдалося завершити пошук камер. Перевірте мережу та спробуйте ще раз."
MANUAL_CHECK_ERROR_MESSAGE = "Не вдалося перевірити камеру. Перевірте її адресу, живлення та мережеве з’єднання."


def _safe_private_host(value):
    try:
        address = ipaddress.ip_address(str(value).strip())
    except ValueError:
        return ""
    if (
        address.version != 4
        or not address.is_private
        or address.is_unspecified
        or address.is_multicast
        or address.is_loopback
        or address.is_link_local
    ):
        return ""
    return str(address)


def _seen(identity, found):
    """The MAC the search saw for this camera goes with its record (devices keeps the camera's own list), and its chip:
    a hint only, for whose camera it is (camera_home)."""
    seen = {"seenMac": (found or {}).get("mac", ""), "seenChip": (found or {}).get("chip", "")}
    return dict(identity, **{k: v for k, v in seen.items() if v})


class DiscoveryWorker(QThread):
    progress = Signal(str, int, int, int)
    live = Signal(object)
    found_one = Signal(object)  # each camera the moment it answers
    done = Signal(object, bool, str)
    WIDE_STAGE = "Пошук в інших частинах мережі"

    def __init__(self, targets, plan=None, saved=None):
        super().__init__()
        self.saved = saved or {}  # camera id -> (its record's LAN address, its MACs)
        self.held = set()  # the cameras that are at that address, though only the tunnel let the search in
        self.targets = targets
        self.plan = plan  # targets worked out here, off the screen's thread (`route print` takes 0.4-2.5 s)
        self.note = ""  # what a search of a large network covered (route_discovery.wide_note)
        self.cancel = threading.Event()

    def stop(self):
        self.cancel.set()
        self.requestInterruption()

    def run(self):
        try:
            wide = []
            if self.plan is not None:
                plan = self.plan()
                if isinstance(plan, dict):  # route_discovery.plan_search: a network larger than /24 comes in two parts
                    self.targets, wide, self.note = plan["targets"], plan["wide"], wide_note(plan)
                else:
                    self.targets = plan
            self.progress.emit("Перевірка маршрутів", 0, len(self.targets), 0)

            def update(done, total, found):
                self.progress.emit("Пошук камер", done, total, found)

            items = discover_targets(self.targets, self.cancel, update, self.found_one.emit)
            if wide and not self.cancel.is_set():
                # The rest of a large network: who is there at all (one knock each), then only those are asked.
                near = len(items)
                self.progress.emit(self.WIDE_STAGE, 0, len(wide), near)
                alive = alive_hosts(
                    wide, self.cancel, progress=lambda d, t: self.progress.emit(self.WIDE_STAGE, d, t, near)
                )
                alive = [h for h in alive if h not in set(self.targets)]
                more = discover_targets(
                    alive,
                    self.cancel,
                    lambda d, t, f: self.progress.emit(self.WIDE_STAGE, len(wide), len(wide), near + f),
                    self.found_one.emit,
                )
                items = sorted(items + more, key=lambda item: int(ipaddress.ip_address(item["host"])))
            self._look_at_held(items)
            self.live.emit(items)
            self.done.emit(items, self.cancel.is_set(), "")
        except Exception:
            self.done.emit([], self.cancel.is_set(), "discovery-failed")

    def _look_at_held(self, items):
        near = {x.get("cameraId") for x in items if not in_tunnel(x.get("host"))}
        for camera_id in {x.get("cameraId") for x in items if in_tunnel(x.get("host"))} - near:
            host, macs = self.saved.get(camera_id) or ("", ())
            if host and still_there(host, macs, self.cancel):
                self.held.add(camera_id)


class ManualWorker(QThread):
    done = Signal(object, str)

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.cancel = threading.Event()

    def run(self):
        try:
            self.done.emit(attach_macs([fingerprint(self.host, self.cancel)])[0], "")
        except Exception:
            self.done.emit({}, "inspection-failed")


class RouteAwareDevices(LegacyDevices):
    # Must not reuse the base class name: PySide6 then silently drops this
    # subclass's signals, properties and slots from the Qt meta-object, so QML
    # cannot see them even though Python calls still work.
    manualChanged = Signal()
    scanStateChanged = Signal()
    firmwarePreparationRequested = Signal(str)
    foundRowsChanged = Signal()
    own_station = None  # () -> this station's id on a camera (camera_agent.own_id)

    def __init__(self):
        super().__init__()
        self._rows = []
        self._before, self._ended_at = [], 0.0  # the last search's cameras, shown while the next one looks
        self._silent, self._count_silent = set(), False  # waiting records the last whole search did not hear
        self._manual_busy = False
        self._manual_result = {}
        self._manual_error = ""
        self._manual_status = "idle"
        self._manual_message = ""
        self._manual_worker = None
        self._leaving = []  # searches that gave their result; their threads may still be ending
        self._manual_requested_host = ""
        self.discoveryChanged.connect(self.scanStateChanged)
        self.discoveryChanged.connect(self._refresh_rows)
        self.changed.connect(self._refresh_rows)
        self._init_discovery_history()

    BEFORE_S = 60

    def _seen_now(self):
        """What the search found; while it looks again (every 10 s in the open window) also what the one just before it
        did, so the rows do not blink."""
        if not self._scanning:
            return self._discovered
        before, hosts = {x.get("host"): x for x in self._before}, {x.get("host") for x in self._discovered}
        # The MACs come at the end of a search (attach_macs): until then the one seen at this address a moment ago.
        found = [
            x if x.get("mac") or not before.get(x.get("host"), {}).get("mac") else dict(x, mac=before[x["host"]]["mac"])
            for x in self._discovered
        ]
        return found + [x for x in self._before if x.get("host") not in hosts]

    def _candidate(self, address):
        """The found camera at this address, or the one «Вказати IP» checked."""
        found = next((x for x in self._seen_now() if _safe_private_host(x.get("host", "")) == address), None)
        if not found and _safe_private_host(self._manual_result.get("host", "")) == address:
            found = self._manual_result
        return found

    @Property("QVariantList", notify=foundRowsChanged)
    def foundRows(self):
        """«Пристрої»: one row a camera (found_rows)."""
        return self._rows

    def _refresh_rows(self):
        seen = self._seen_now()
        me = self.own_station() if self.own_station and any(x.get("pilot") for x in seen) else ""
        rows = found_rows.rows(self._items, seen, self._saved_for, me)
        unheard = {r["id"] for r in rows if not r["seen"]}
        self._silent = unheard if self._count_silent else self._silent & unheard
        self._count_silent = False
        for row in rows:
            if row["id"] in self._silent:
                row["where"] += " · на останній пошук не відповіла"
        if rows != self._rows:
            self._rows = rows
            self.foundRowsChanged.emit()

    def _init_discovery_history(self):
        with self._connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS discovery_history(host TEXT PRIMARY KEY,last_seen INTEGER NOT NULL DEFAULT 0,openipc INTEGER NOT NULL DEFAULT 0)"
            )

    def _remember_host(self, host, openipc=False):
        address = _safe_private_host(host)
        if not address:
            return
        with self._connect() as db:
            db.execute(
                "INSERT INTO discovery_history(host,last_seen,openipc) VALUES(?,strftime('%s','now'),?) ON CONFLICT(host) DO UPDATE SET last_seen=excluded.last_seen,openipc=MAX(discovery_history.openipc,excluded.openipc)",
                (address, int(bool(openipc))),
            )

    def _known_hosts(self):
        hosts = {host for item in self._items if (host := _safe_private_host(item.get("host", "")))}
        with self._connect() as db:
            for row in db.execute("SELECT host FROM discovery_history ORDER BY last_seen DESC"):
                host = _safe_private_host(row[0])
                if host:
                    hosts.add(host)
        return sorted(hosts)

    def _saved_for(self, found):
        """The saved camera a found one is: by its id, its chip serial, its MAC, then its address
        (camera_identity.match_saved)."""
        found = found or {}
        chip = found.get("chip", "")
        match = match_saved(self._items, found.get("host", ""), found.get("mac", ""), found.get("cameraId", ""), chip)
        if match and chip and chip_of(match) == normalize_chip(chip):
            return match  # the chip's own serial proves it, whatever firmware runs now
        if match and found.get("cameraId") != match.get("id"):
            prepared = (match.get("openipcIdentity") or {}).get("prepared") or {}
            if prepared and bool(prepared.get("ours")) != bool(found.get("ours")):
                # Another firmware than the saved camera runs (our «Uhiles» has no web page, the official one has):
                # an old MAC or address proves nothing (owner's camera, 2026-12-08: a device on the camera's old
                # address took its record and it left the home screen).
                return None
        return match

    def _follow(self, existing, item, tunnel=True):
        """The camera said its id (our firmware, after the station's key login) at a new address: its record goes
        there, whatever the record says otherwise (owner, 2026-12-08: the search showed the old address).
        ``tunnel`` False: a tunnel address is its second way, not where it moved (a search finds one camera at both)."""
        host = str(item.get("host") or "")
        if not tunnel and in_tunnel(host):
            return False
        if (
            existing
            and not existing.get("archived")
            and item.get("cameraId")
            and item.get("cameraId") == existing.get("id")
            and host
            and host != str(existing.get("host") or "")
        ):
            self.take_host(existing["id"], host, "")
            return True
        return False

    def _set_manual(self, status, message="", error=""):
        self._manual_status = status
        self._manual_message = message
        self._manual_error = error
        self.manualChanged.emit()

    @Property(bool, notify=manualChanged)
    def manualBusy(self):
        return self._manual_busy

    @Property("QVariantMap", notify=manualChanged)
    def manualResult(self):
        return self._manual_result

    @Property(str, notify=manualChanged)
    def manualError(self):
        return self._manual_error

    @Property(str, notify=manualChanged)
    def manualStatus(self):
        return self._manual_status

    @Property(str, notify=manualChanged)
    def manualMessage(self):
        return self._manual_message

    @Property(str, notify=scanStateChanged)
    def scanStatus(self):
        return self._status

    @Property(str, notify=scanStateChanged)
    def scanNote(self):
        """What the last search of a network larger than this PC's /24 covered ("" for an ordinary network)."""
        return getattr(self, "_scan_note", "")

    @Property(int, notify=scanStateChanged)
    def scanDone(self):
        return self._pd

    @Property(int, notify=scanStateChanged)
    def scanTotal(self):
        return self._pt

    @Slot()
    def discoverOpenIPC(self):
        if self._scanning:
            return
        # Тести 2.1.3: system_routes (`route print`) on the screen's thread stood 0.4-2.5 s at start and «Вийти»:
        # the plan is made in the worker.
        self._before = self._discovered if time.monotonic() - self._ended_at < self.BEFORE_S else []
        self._discovered = []
        self._scanning = True
        self._stage = "Планування"
        self._pd = 0
        self._pt = 0
        self._found = 0
        self._status = "Скануються лише безпечні приватні маршрути"
        self._scan_note = ""
        self.discoveryChanged.emit()
        worker = DiscoveryWorker(
            [],
            plan=lambda: plan_search(interfaces(), system_routes(), self._known_hosts()),
            saved={
                x["id"]: (x["host"], known_macs(x))
                for x in self._items
                if x.get("id") and x.get("host") and not in_tunnel(x["host"])
            },
        )
        self._worker = worker
        worker.progress.connect(self._on_progress)
        worker.live.connect(self._on_live)
        worker.found_one.connect(self._on_found_one)
        worker.done.connect(self._on_done)
        worker.finished.connect(self._search_ended)
        worker.start()

    def _on_progress(self, stage, done, total, found):
        self._stage = stage
        self._pd = done
        self._pt = total
        self._found = found
        self.discoveryChanged.emit()

    def _on_live(self, items):
        self._discovered = items
        self._found = len(items)
        self.discoveryChanged.emit()

    def _on_found_one(self, item):
        """A camera answered during the sweep: it is in «Пристрої» at once (saved again with its MAC at the end)."""
        if not self._scanning or not isinstance(item, dict):
            return
        self._take(item)
        if not any(x.get("host") == item.get("host") for x in self._discovered):
            self._discovered = self._discovered + [item]
            self._found = len(self._discovered)
            self.discoveryChanged.emit()

    def _take(self, item, tunnel=False):
        """Saves one found camera (a «found» record, or the saved one updated); its id when the firmware must be
        prepared, else ''. ``tunnel``: found nowhere else, so its record may take a tunnel address (_follow)."""
        self._remember_host(item.get("host", ""), item.get("openipc", False))
        if item.get("camera") is True:
            self.markObserved(item.get("host", ""))
        if not (item.get("openipc") and item.get("identityVerified")):
            return ""
        identity = normalize_openipc_identity(item.get("identity", {}), item.get("evidence", []))
        item["identity"] = identity
        readiness = camera_onboarding({**item, "identity": identity})
        existing = self._saved_for(item)
        self._follow(existing, item, tunnel)
        if existing and item.get("ours") and item.get("cameraId") == existing.get("id"):
            # Our camera, known by its id: only its address follows (its record is the station's), and the hint a record
            # of an earlier version does not have yet.
            self.note_seen_chip(existing["id"], item.get("chip", ""))
            return ""
        # An archived camera (a lost one too) is never changed by a search: it stays as the archive says.
        if (
            readiness["stageable"]
            and not (existing and existing.get("archived"))
            and (readiness["ready"] or not (existing and existing.get("onboardingState") == "ready"))
        ):
            did = self.saveDiscoveredCamera(
                "",
                item["host"],
                _seen(identity, item),
                item.get("streams", []),
                readiness["state"],
                existing.get("id", "") if existing else "",
            )
            if did and readiness["state"] == "pending-firmware" and self._added(did):
                return did
        return ""

    def _let_go(self, worker):
        """The result is here, the thread may still be ending: a running QThread that Python destroys ends the whole
        station («QThread: Destroyed while thread is still running»), so it is held until it has finished."""
        if worker is not None and worker.isRunning():
            self._leaving.append(worker)

    def _search_ended(self):
        self._leaving = [w for w in self._leaving if w.isRunning()]

    def _on_done(self, items, cancelled, error):
        firmware_device = ""
        # The same camera answers in the LAN and in the tunnel: the record keeps the LAN one, and a search that was cut
        # short did not look everywhere.
        near = {x.get("cameraId") for x in items if not in_tunnel(x.get("host"))}
        near |= getattr(self._worker, "held", set())  # there too, only the login failed this time
        for item in items:
            did = self._take(item, tunnel=not cancelled and not error and item.get("cameraId") not in near)
            firmware_device = firmware_device or did
        note = getattr(self._worker, "note", "")
        self._discovered = items
        self._scanning = False
        self._ended_at, self._count_silent = time.monotonic(), not cancelled and not error
        self._let_go(self._worker)
        self._worker = None
        self._stage = "Скасовано" if cancelled else ("Помилка" if error else "Готово")
        self._status = DISCOVERY_ERROR_MESSAGE if error else ("Пошук скасовано" if cancelled else "Пошук завершено")
        # A large network: what was and was not checked, said as it is («Пристрої» shows it under the search line).
        self._scan_note = "" if error or cancelled else str(note or "")
        self._pd = self._pt
        self._found = len(items)
        self.discoveryChanged.emit()
        if not cancelled and not error and firmware_device:
            self.firmwarePreparationRequested.emit(firmware_device)

    @Slot(str)
    def invalidateManualIp(self, value):
        address = _safe_private_host(value)
        current = _safe_private_host(self._manual_result.get("host", "")) if self._manual_result else ""
        if self._manual_status in ("verified", "added", "staged", "candidate", "auth-required", "error") and (
            not address or address != current
        ):
            self._manual_result = {}
            self._manual_requested_host = ""
            self._set_manual("idle", "", "")

    def stopSearches(self):
        """The station quits: the camera searches stop asking (what is already asked ends within PROBE_TIMEOUT). Nobody
        told them, and the process stayed over a minute behind its closed window (trial 2.1.54-rc1, 2026-12-26)."""
        for worker in (self._worker, self._manual_worker):
            if worker is not None:
                worker.cancel.set()

    def searchesStopped(self):
        """False while a search still runs: Python must not destroy its running QThread (as with updater.stopped)."""
        return not any(w is not None and w.isRunning() for w in (self._worker, self._manual_worker, *self._leaving))

    @Slot(str)
    def inspectManualIp(self, value):
        if self._manual_busy:
            return
        address = _safe_private_host(value)
        self._manual_result = {}
        self._manual_requested_host = address
        if not address:
            self._set_manual("error", "", "Вкажіть коректну приватну IPv4-адресу")
            return
        self._remember_host(address, False)
        self._manual_busy = True
        self._manual_status = "checking"
        self._manual_message = "Перевіряємо камеру…"
        self._manual_error = ""
        self.manualChanged.emit()
        worker = ManualWorker(address)
        self._manual_worker = worker
        worker.done.connect(self._on_manual_done)
        worker.finished.connect(self._search_ended)
        worker.start()

    def _on_manual_done(self, result, error):
        requested = self._manual_requested_host
        self._manual_busy = False
        self._let_go(self._manual_worker)
        self._manual_worker = None
        if error:
            self._manual_result = {}
            self._set_manual("error", "", MANUAL_CHECK_ERROR_MESSAGE)
            return
        result_host = _safe_private_host(result.get("host", ""))
        if not requested or result_host != requested:
            self._manual_result = {}
            self._set_manual("error", "", "Результат перевірки не відповідає поточній адресі")
            return
        if not result.get("camera"):
            self._manual_result = {}
            self._set_manual("error", "", "На цій адресі не знайдено доступної камери")
            return
        self._manual_result = result
        self._remember_host(result_host, result.get("openipc", False))
        self.markObserved(result_host)
        if result.get("openipc") and result.get("identityVerified"):
            identity = normalize_openipc_identity(result.get("identity", {}), result.get("evidence", []))
            self._manual_result["identity"] = identity
            self._set_manual("verified", "OpenIPC підтверджено")
        elif result.get("authRequired"):
            self._set_manual("auth-required", "Камера доступна. Для підтвердження OpenIPC потрібен логін.")
        else:
            self._set_manual("candidate", "Камера доступна, але OpenIPC не підтверджено.")

    @Slot(str, str, str, str, result=str)
    def authenticateAndAdd(self, host, name, username, password):
        address = _safe_private_host(host)
        if not address:
            self._set_manual("error", "", "Некоректна адреса камери")
            return ""
        result = fingerprint(address, threading.Event(), str(username or "").strip(), str(password or ""))
        if not result.get("openipc") or not result.get("identityVerified"):
            self._set_manual("error", "", "Невірний логін/пароль або OpenIPC не підтверджено")
            return ""
        seen = next((x for x in self._seen_now() if x.get("host") == address), None) or self._manual_result or {}
        if seen.get("host") == address and seen.get("mac"):
            result["mac"] = seen["mac"]
        self._manual_result = result
        for index, item in enumerate(self._discovered):
            if item.get("host") == address:
                self._discovered[index] = result
                break
        else:
            self._discovered.append(result)
        self.discoveryChanged.emit()
        did = self.addDiscovered(address, name, True)
        return did

    @Slot(str, str, bool, result=str)
    def addDiscovered(self, host, name, verified):
        address = _safe_private_host(host)
        if not address:
            self._set_manual("error", "", "Некоректна адреса камери")
            return ""
        candidate = self._candidate(address)
        identity = (
            normalize_openipc_identity(candidate.get("identity", {}), candidate.get("evidence", []))
            if candidate
            else normalize_openipc_identity()
        )
        if (
            not candidate
            or not candidate.get("openipc")
            or not candidate.get("identityVerified")
            or not identity.get("verified")
        ):
            self._set_manual("error", "", "OpenIPC identity недостатньо підтверджена для додавання")
            return ""
        assessed = camera_onboarding({**candidate, "identity": identity})
        existing = self._saved_for(candidate)
        if existing and existing.get("archived"):
            self._set_manual("error", "", "Ця камера в архіві. Відновіть її в «Пристрої» → «Архів».")
            return ""
        if self._follow(existing, candidate):
            existing = next((x for x in self._items if x.get("id") == existing.get("id")), existing)
        if not assessed["stageable"]:
            self._set_manual("error", "", assessed["reason"])
            return ""
        if existing and existing.get("onboardingState") == "ready" and not assessed["ready"]:
            self.markObserved(address)
            self._manual_result = candidate
            self._set_manual("added", "✓ Камера вже на головному екрані")
            return existing["id"]
        if existing and existing.get("onboardingState") == assessed["state"] and assessed["state"] != "ready":
            self.markObserved(address)
            self._manual_result = candidate
            self._set_manual("staged", assessed["reason"])
            return existing["id"]
        self._remember_host(address, True)
        did = self.saveDiscoveredCamera(
            name,
            address,
            _seen(identity, candidate),
            candidate.get("streams", []),
            assessed["state"],
            existing.get("id", "") if existing else "",
        )
        if not did:
            self._set_manual("error", "", "Не вдалося зберегти камеру")
            return ""
        self._manual_result = candidate
        if not self._added(did):
            # «Додавання камери» (owner, 2026-12-05): the window takes it from here (QML opens it for this id).
            self._set_manual("found", "Камеру знайдено")
            return did
        if assessed["state"] == "ready":
            self._set_manual("added", "✓ Камеру додано на головний екран")
        else:
            self._set_manual("staged", assessed["reason"])
            if assessed["state"] == "pending-firmware":
                self.firmwarePreparationRequested.emit(did)
        return did

    @Slot(str, result="QVariantMap")
    def onboardingReadiness(self, host):
        address = _safe_private_host(host)
        candidate = self._candidate(address)
        if not candidate:
            return camera_onboarding(None)
        identity = normalize_openipc_identity(candidate.get("identity", {}), candidate.get("evidence", []))
        return camera_onboarding({**candidate, "identity": identity})

    @Slot(str)
    def stageDiscovered(self, host):
        address = _safe_private_host(host)
        candidate = self._candidate(address)
        if not candidate:
            return
        identity = normalize_openipc_identity(candidate.get("identity", {}), candidate.get("evidence", []))
        assessed = camera_onboarding({**candidate, "identity": identity})
        if not assessed["stageable"] or assessed["ready"]:
            return
        existing = self._saved_for(candidate)
        if existing and existing.get("archived"):
            return
        did = self.saveDiscoveredCamera(
            "",
            address,
            _seen(identity, candidate),
            candidate.get("streams", []),
            assessed["state"],
            existing.get("id", "") if existing else "",
        )
        if did and assessed["state"] == "pending-firmware" and self._added(did):
            self.firmwarePreparationRequested.emit(did)

    def _added(self, did):
        """The camera is on the home screen (or being added); a 'found' one waits for «Додавання камери»."""
        item = next((x for x in self._items if x.get("id") == did), {})
        return item.get("onboardingState") in ("ready", "adding", "pending-firmware", "pending-video")

    @Slot(str, str, str, int, str, result=bool)
    def updateDevice(self, did, name, host, port, notes):
        name = name.strip()
        host = host.strip()
        from devices import valid_host

        if not valid_host(host):
            return False
        if not any(x['id'] == did for x in self._items) or not self._protect_change():
            return False
        try:
            with self._connect() as db:
                changed = (
                    db.execute(
                        "UPDATE devices SET name=?,host=?,port=?,notes=?,last_observed_at=CASE WHEN host<>? THEN 0 ELSE last_observed_at END WHERE id=?",
                        (name, host, max(1, min(int(port), 65535)), notes.strip(), host, did),
                    ).rowcount
                    > 0
                )
        except Exception:
            return False
        if not changed:
            return False
        self._remember_host(host, False)
        self._load()
        self.changed.emit()
        self.deviceUpdated.emit()
        return True


Devices = RouteAwareDevices
