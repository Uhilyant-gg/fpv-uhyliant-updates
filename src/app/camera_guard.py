"""Our small guard on the camera (owner, 2026-12-03, from the R2D2 list: items 10, 15, 16).

A busybox shell script in Uhiles' image (/usr/bin/uhguard, fpv-uhyliant-firmware), started at boot; the station
leaves it notes and asks it for a report:

* 10 — the network watchdog: while the station talks to the camera it leaves a note on it every 20 s and
  at once when the arm state changes (``/tmp/uh_station``: armed 1 / 0 / u = unknown, the station's
  address, the camera's own uptime — not its wall clock, which an NTP jump moves). When the notes stop for
  3 minutes the camera restarts its network, after 15 minutes it reboots — but only when the last note
  said "not armed" (0) (armed or unknown: a drone maybe in the air keeps its video whatever happens), and only after the station was seen since boot, so a camera on the bench without a station is
  never rebooted in a loop.
* 16 — Wi-Fi off after ARM: the camera's Wi-Fi is switched off while armed (less heat and radio noise near
  the video), unless the station or the camera's default route goes through that Wi-Fi; back on after disarm.
* the camera forgets the operator at power-on (owner, 2026-12-05, option «А»): an early boot script (S01uhforget in
  the image) clears the station's address from the video settings (the station writes it again after every
  connection).
* 15 — the read-only «Перевірити камеру» is gone (owner 2026-12-10): the station checks by itself (the agent's report,
  «Підготовка камери») and shows only problems.

"""

from __future__ import annotations

import re
import secrets
import threading
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import camera_journal
import json_store
from camera_agent_wire import NOTE_FRESH_S, STATION_NOTE
from camera_touch import CameraTouch
import who_flies

NOTE_EVERY_MS = 20000
# The note every 20 s also while the agent answers: it counts for 60 s (NOTE_FRESH_S), one may get lost. It goes through one
# kept SSH session, no login a note.
WATCH_ARMED_MS = 500  # a changed arm state is noted on the camera at once, not at the next 20 s note
RESTART_NET_S = 180
REBOOT_S = 900
REBOOT_GONE_S = 10.0  # a camera told to reboot cannot have come back sooner
REBOOT_WAIT_S = camera_journal.RESTART_CALM_S  # not back by then: no more «перезавантажується…», what it sees is shown
REBOOT_NOTE = "Камера перезапускається — відео повернеться приблизно за хвилину"
GUARD = "/usr/bin/uhguard"
INIT = "/etc/init.d/S99uhguard"
FORGET = "/etc/init.d/S01uhforget"
NOTE = STATION_NOTE  # the single old file; every station's own one is NOTE.<its id> (note_command)
UPTIME = "/proc/uptime"  # seconds since boot: never jumps, unlike `date +%s`


ASKING_NOTE = "Перевіряю, чи ніхто зараз не летить на цій камері (після її ввімкнення до 2 хв)…"
ARMED_NOTE = "Мотори увімкнено: камеру не перезапускаю"
UNKNOWN_NOTE = "Невідомо, чи ніхто зараз не летить на цій камері: не перезапускаю. Спробуйте ще раз або, якщо дрон на землі, вимкніть і ввімкніть живлення камери"
FLOWN_NOTE = "На цій камері зараз летять: камеру не перезапускаю"
STATION_ID = re.compile(r"[0-9a-f]{6,16}")


def note_command(armed: bool | None, me: str) -> str:
    """The station's note: armed 1 / 0 / u (unknown); the camera fills in its uptime and the station's address.

    Every station (``me``, its own id) has its own file, so one that knows nothing never hides another one's armed drone
    (audit 2.1.48 F9). Camera firmware up to 2.1.48 reads only the single old file: it is written too, except over
    another station's fresh «armed=1»."""
    a = "u" if armed is None else (1 if armed else 0)
    temp = NOTE.replace("uh_station", ".uh_note") + f".{me}"  # never seen by those who read NOTE.*
    return (
        f"uh_t=$(cut -d. -f1 {UPTIME}); uh_note() {{ printf 'at=%s\\narmed={a}\\nstation=%s\\nid={me}\\n' \"$uh_t\" "
        f"\"$(echo $SSH_CLIENT | cut -d' ' -f1)\" > {temp} && mv {temp} \"$1\"; }}; "
        f"uh_note {NOTE}.{me}; uh_at=$(sed -n 's/^at=//p' {NOTE} 2>/dev/null); "
        f"if grep -qsx armed=1 {NOTE} && ! grep -qx id={me} {NOTE} "
        f"&& [ $((uh_t - ${{uh_at:-0}})) -le {NOTE_FRESH_S} ]; then :; else uh_note {NOTE}; fi"
    )


class CameraGuard(QObject):
    changed = Signal()
    _done = Signal(str, object)

    def __init__(
        self,
        devices,
        connections,
        shell_for,
        armed=lambda: None,
        run_async=True,
        every_ms=NOTE_EVERY_MS,
        on_ground=None,
        memory=None,
        touch=None,
        station=lambda: "",
        pilot_notes=lambda device_id: False,
        sleep=time.sleep,
    ):
        super().__init__()
        self._devices, self._connections, self._shell_for = devices, connections, shell_for
        self._sleep = sleep
        self._armed = armed
        # The camera's ⚙ on the home screen (owner, 2026-12-05 «менше кнопок»): there the station is not flying it
        # and has no flight-controller link at all; on_ground() says so (the UART audit's rule). None = armed only.
        self._on_ground = on_ground
        # Does another station fly this camera (camera_touch)? This station's own arm state is judged in _reboot.
        self._touch = touch or CameraTouch(armed=armed)
        self._station, self._station_id = station, ""  # this station's id on the cameras (the agent's owner id)
        # Another station flies this camera and leaves the notes itself (camera_agent.pilot_notes): a login of this one
        # would only take the camera's one core from the pilot's video.
        self.pilot_notes = pilot_notes
        # camera_agent: nobody restarts the camera of a drone another station flies (known / its note in the same login),
        # a confirmed restart included.
        self.flown_by_other = self.restart_held = lambda device_id: False
        self.answers_here = lambda device_id: False  # camera_agent: this station itself flies it, its agent says so
        self.flown_unsure = lambda device_id: False  # ... only a guess yet: waited for (who_flies.settle)
        self.note_flown = lambda device_id, shell: who_flies.says_flown(shell, self._me())
        self._report_for = ""  # the camera the last reboot was about
        self._reboot_at = None
        self._run_async = run_async
        # The notes go through ONE kept SSH session (owner's camera, 2026-12-09: a fresh login for every note was the
        # ~1 «Pubkey auth succeeded» a minute left while the agent answered); a failed one is dropped, the next note
        # logs in again.
        self._lock = threading.Lock()
        self._session = None
        self._session_cm = None
        self._session_host = ""
        self._busy = False
        self._asking = False  # a restart is on its way, from the press to its end
        self._waits = False  # ... and waits for a clear word on who flies: this station's own notes go on meanwhile
        self._installed_on = ""
        # The camera noted last, kept on disk (owner's drone 2026-12-11 20:33: the station restarted for an update and
        # stayed on the home screen; the new run knew no flown camera, so uhguard rebooted it 180 s after the old
        # run's last note). The next run goes on noting it from its first tick.
        self._memory = memory
        self._remembered = self._own_id = ""
        if memory is not None:
            try:
                kept = json_store.read_json_dict(memory)
                self._remembered = str(kept.get("device") or "")
                self._own_id = str(kept.get("station") or "")
            except Exception:  # noqa: BLE001 - nothing remembered
                self._remembered = ""
        self._noted = "none"  # the arm state of the last note the camera got (True / False / None)
        self._quiet_until = 0.0  # after a failed note: no new try at every watch tick
        self._message = ""
        self._restarting = ""  # camera_journal's window of the reboot the station sent
        self._done.connect(self._finish)
        self._timer = QTimer(self)
        self._timer.setInterval(every_ms)
        self._timer.timeout.connect(self.tick)
        self._watch = QTimer(self)  # the arm state changed: the camera hears it at once
        self._watch.setInterval(WATCH_ARMED_MS)
        self._watch.timeout.connect(self.armedChanged)

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy or self._asking

    @Property(str, notify=changed)
    def doubt(self):
        """The last restart waits, or was given up, because nobody can say who flies ("" = no such thing)."""
        return self._message if self._message in (ASKING_NOTE, UNKNOWN_NOTE) else ""

    @Property(bool, notify=changed)
    def rebooting(self):
        """A reboot was sent and the camera has not answered since."""
        return self._reboot_at is not None and time.monotonic() - self._reboot_at < REBOOT_WAIT_S

    @Property(str, notify=changed)
    def reportFor(self):
        """The camera the last reboot was about (the camera's ⚙ shows only its own)."""
        return self._report_for

    @Property(str, notify=changed)
    def message(self):
        return self._message

    def start(self):
        self._timer.start()
        self._watch.start()
        QTimer.singleShot(3000, self.tick)

    def stop(self):
        self._timer.stop()
        self._watch.stop()
        self._drop_session()

    def _with_session(self, host, action):
        with self._lock:
            if self._session is None or self._session_host != host:
                self._drop_locked()
                cm = self._shell_for(host)
                self._session = cm.__enter__()
                self._session_cm, self._session_host = cm, host
            session = self._session
        try:
            return action(session)
        except Exception:
            self._drop_session()
            raise

    def _drop_session(self):
        with self._lock:
            self._drop_locked()

    def _drop_locked(self):
        if self._session_cm is not None:
            try:
                self._session_cm.__exit__(None, None, None)
            except Exception:
                pass
        self._session = self._session_cm = None
        self._session_host = ""

    def _host(self):
        # Back on the home screen the station still talks to the camera it flew (its agent 2×/s): the notes go on.
        # Uhiles' uhguard reboots a disarmed camera 180 s after the last note (owner's drone over Starlink
        # 2026-12-11: «no station for 187 s: reboot» 3 minutes after «Вийти»; the next «Почати політ» met a camera
        # still starting). A camera never flown this run has no note on it and its guard does nothing.
        device = getattr(self._devices, "activeId", "") or self._installed_on or self._remembered or ""
        return (self._connections.control_host(device) if device else ""), device

    def _me(self) -> str:
        """This station's id in its notes: the one its agent has on the camera; without a key store one of its own,
        kept on disk."""
        if self._station_id:
            return self._station_id
        try:
            found = str(self._station() or "")
        except Exception:  # noqa: BLE001 - no key store
            found = ""
        if STATION_ID.fullmatch(found):
            self._station_id = found
            return found
        if not STATION_ID.fullmatch(self._own_id):
            self._own_id = secrets.token_hex(8)
            self._save_memory()
        return self._own_id

    def _run(self, work):
        if self._run_async:
            threading.Thread(target=work, name="camera-guard", daemon=True).start()
        else:
            work()

    def _armed_now(self) -> bool | None:
        """True / False as the flight controller says; None = unknown (no fresh telemetry)."""
        try:
            value = self._armed()
        except Exception:  # noqa: BLE001 - unknown
            return None
        return None if value is None else bool(value)

    @Slot()
    def armedChanged(self):
        """The station calls this (or the watch timer does) when the arm state may have changed: a new
        state goes to the camera at once instead of at the next 20 s note."""
        self._restart_over()
        if self._armed_now() != self._noted and time.monotonic() >= self._quiet_until:
            self.tick()

    def _restart_over(self):
        """The restarted camera answers again, or did not come back in time: the note about it goes away (bench
        2.1.44: it stayed in the ⚙ after the camera was back)."""
        if self._message == REBOOT_NOTE and not camera_journal.restart_pending(self._restarting):
            self._message, self._reboot_at = "", None
            self.changed.emit()

    @Slot()
    def tick(self):
        host, device = self._host()
        if self._busy or not host:
            return
        if self._left_to_pilot(device):
            self._noted = "none"  # this station's turn again: noted within WATCH_ARMED_MS
            return
        self._busy = True
        armed = self._armed_now()
        # The scripts are put on the camera only by «Підготовка камери» (camera_prepare); here, once per camera,
        # a guard that is there but stopped is started again.
        install = self._installed_on != device
        me = self._me()

        def note(shell):
            if install:
                shell.run(f"pidof uhguard >/dev/null || {{ [ -x {INIT} ] && {INIT} start; }}; true")
            shell.run(note_command(armed, me))

        def work():
            try:
                self._with_session(host, note)
                result = ("note", device if install else "", armed)
            except Exception:
                result = ("note", None, "none")
            self._done.emit("note", result)

        self._run(work)

    def _left_to_pilot(self, device) -> bool:
        try:
            return bool(self.pilot_notes(device))
        except Exception:  # noqa: BLE001 - not known: noted as ever
            return False

    @Slot()
    def reboot(self):
        """«Перезавантажити камеру» (owner, 2026-12-03; later the Raspberry Pi too): never while the drone is
        armed, the pilot confirms first in the window."""
        self._reboot(*self._host(), ground=False)

    @Slot(str)
    def rebootFor(self, device_id):
        """From the camera's ⚙ on the home screen (owner, 2026-12-05): the station is not flying that camera."""
        device_id = str(device_id or "")
        self._reboot(self._connections.control_host(device_id) if device_id else "", device_id, ground=True)

    @Slot()
    def rebootConfirmed(self):
        """«Обладнання» → «Камера» (owner 2026-12-16: allowed in the air too). Only after the window's own question,
        which says in red what goes away while the drone is or may be flying."""
        if not self.rebooting:
            self._reboot(*self._host(), ground=False, confirmed=True)

    def _noted_flown(self, device, shell, confirmed, waited):
        """True / False / None (not known yet), by the table of who_flies.settle."""
        if confirmed and self.restart_held(device):
            return True  # known since the press
        try:
            return self.note_flown(device, shell)
        except Exception:  # noqa: BLE001 - a note that cannot be read does not stop the pilot's own confirmed restart
            if confirmed and self.answers_here(device):
                return False
            if self.restart_held(device):
                return True
            if confirmed or waited or self.flown_unsure(device):
                return None
            raise

    def _reboot(self, host, device, ground, confirmed=False):
        # A confirmed reboot is never dropped because a note to the camera is on its way.
        if self._asking or (self._busy and not confirmed):
            return
        self._report_for = device
        on_ground = ground and self._on_ground is not None and bool(self._on_ground())
        if not confirmed and self._armed_now() is None and not on_ground:
            self._message = "Станція не знає, чи увімкнені мотори (немає даних польотника): камеру не перезапускаю"
        elif not confirmed and self._armed_now() is True:
            self._message = ARMED_NOTE
        elif not host:
            self._message = "Камера не підключена"
        elif (
            self.restart_held(device)
            if confirmed
            else self._touch.why(device) == "flying" or (self.flown_by_other(device) and not self.flown_unsure(device))
        ):
            self._message = FLOWN_NOTE
        else:
            self._busy, self._asking, self._waits = True, True, False
            armed_before = self._armed_now() is True  # the window's question was about this
            self._reboot_at = time.monotonic() if confirmed else None
            self._message = "Перезапускаю камеру…"
            self._restarting = device or host
            camera_journal.restart_begins(self._restarting, (host,))
            self.changed.emit()

            def work():
                try:
                    with self._shell_for(host) as shell:
                        # The camera's own notes last: a station outside the group may fly it. Confirmed: «armed» is
                        # no obstacle, this pilot may restart the camera of the drone they fly themselves.
                        waited = []

                        def ask():
                            if waited and self._armed_now() is True and not armed_before:
                                return "armed"  # taken off since the press
                            if not confirmed and waited and self._touch.why(device):
                                return self._touch.why(device)
                            try:
                                if not confirmed and self._touch.look(shell):
                                    return True
                            except Exception:  # noqa: BLE001 - the camera fell silent during the wait: asked again
                                if not waited:
                                    raise
                                return None
                            return self._noted_flown(device, shell, confirmed, waited)

                        def waiting():
                            if not waited:
                                waited.append(True)
                                self._done.emit("asking", None)

                        held = who_flies.settle(ask, waiting, self._sleep, time.monotonic)
                        if held is False and waited and self._armed_now() is True and not armed_before:
                            held = "armed"  # ... while the last question was on its way
                        result = (
                            "unknown" if held is None else "armed" if held == "armed" else "flown" if held else True
                        )
                        if result is True:
                            if waited:
                                self._done.emit("clear", (confirmed, host))
                            # Answer first, then reboot, so the command comes back before the camera goes.
                            shell.run("sync; (sleep 1; reboot) >/dev/null 2>&1 &")
                except Exception:
                    result = None
                self._done.emit("reboot", result)

            self._run(work)
            return
        self.changed.emit()

    def _remember(self, device):
        if device == self._remembered or self._memory is None:
            return
        self._remembered = device
        self._save_memory()

    def _save_memory(self):
        if self._memory is None:
            return
        kept = {"device": self._remembered}
        if self._own_id:
            kept["station"] = self._own_id
        try:
            json_store.write_json_atomic(self._memory, kept)
        except Exception:  # noqa: BLE001 - only the next run's first notes depend on it
            pass

    def _finish(self, kind, result):
        if kind == "asking":  # the restart goes on waiting for the word: nothing was sent, nothing is expected
            self._busy, self._waits, self._reboot_at, self._message = False, True, None, ASKING_NOTE
            camera_journal.restart_ends(self._restarting, sent=False)
            self.changed.emit()
            return
        if kind == "clear":  # the word came: sent now, its time begins now
            self._reboot_at, self._message = time.monotonic() if result[0] else None, "Перезапускаю камеру…"
            camera_journal.restart_begins(self._restarting, result[1:])
            self.changed.emit()
            return
        if not (kind == "reboot" and self._waits):  # ... a note of this station may be on its way meanwhile
            self._busy = False
        if kind == "note":
            _, installed, noted = result
            if installed:
                self._installed_on = installed
                self._remember(installed)
            self._noted = noted
            if noted != "none":
                # The camera answers again (an answer in the first seconds is the one before it went down).
                if self._reboot_at is not None and time.monotonic() - self._reboot_at >= REBOOT_GONE_S:
                    self._reboot_at = None
            if installed is None:
                self._quiet_until = time.monotonic() + 5
            if noted != "none" and self._armed_now() != noted:
                QTimer.singleShot(0, self.armedChanged)  # it changed again while the note was on its way
        elif kind == "reboot":
            self._asking = self._waits = False
            self._installed_on = ""  # the guard is checked again once the camera is back
            sent = result is True
            camera_journal.restart_ends(self._restarting, sent=sent)
            if not sent:
                self._reboot_at = None
            why = {"flown": FLOWN_NOTE, "unknown": UNKNOWN_NOTE, "armed": ARMED_NOTE}
            self._message = REBOOT_NOTE if sent else why.get(result, "Камера не відповіла")
        self.changed.emit()
