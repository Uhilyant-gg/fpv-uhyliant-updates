"""Two copies of the firmware on the camera (A/B; docs/superpowers/specs/2026-12-22-camera-ab-update-design.md).

The camera's own program `uhupgrade` writes the copy that does not run, starts it on trial and keeps it only when it
proves itself (video, agent, a station that hears it); else the boot loader returns to the copy that worked. Here is
what the station needs of it:

* look() / parse(): which copies the camera has and how its last update ended (`uhupgrade status`);
* Install: «Оновити» through `uhupgrade install` (camera_reflash calls it for every camera of ours). The camera is
  asked first: one that cannot have two copies loses nothing and gets the one-copy update as before, said plainly;
* CopiesWatch: after an update, and for any camera found on a trial start: follows it until the new copy is confirmed,
  the camera is back on the previous one, or it does not return. «▶» and ARM wait meanwhile (blockFor).

An older firmware has no `uhupgrade`, an older package does not carry it: both are updated exactly as before. An older
station's `sysupgrade` on a camera with two copies is taken over by the camera itself.
"""

from __future__ import annotations

import io
import re
import tarfile
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal, Slot

import camera_guard
import camera_setup
import firmware_pin

OWN_TOOL = "/usr/bin/uhupgrade"  # the running image's: later it also checks the new image's signature
SENT_TOOL = "/tmp/uh-upgrade"  # the package's, for a camera whose firmware has none yet
LOG = "/tmp/uh-copies.log"
SPLIT = "--uh-copies--"
# Read-only. An image without uhupgrade answers its version and uptime only. fresh=1: the camera has restarted since the
# station's last command of uhupgrade (run() leaves its log in /tmp, and /tmp is RAM).
LOOK = (
    f"{firmware_pin.RELEASE_COMMAND}; echo '{SPLIT}'; echo up=$(cut -d. -f1 /proc/uptime); [ -e {LOG} ] || echo fresh=1; "
    f"[ ! -x {OWN_TOOL} ] || {OWN_TOOL} status 2>/dev/null; true"
)
# The boot loader answered already, by the two words uhupgrade itself goes by (ask_loader): the answer to its question, or
# settings that pick copies already. The second one alone: the first change was cut or its trials failed, and the old
# firmware, whose kernel divides the flash itself, runs as the only copy again (bench 2026-12-25, step 7.1).
ASKED = 'grep -q uhprobe=ok /proc/cmdline || [ "$(fw_printenv -n uh_ab 2>/dev/null)" = 1 ]'
# The camera confirms a trial only once a station noted whether the drone is armed (camera_guard's note). The camera's
# own guard gets notes for the flown camera only, so a trial start without any note gets one here.
HAS_NOTE = f"ls {camera_guard.NOTE}* >/dev/null 2>&1"
LINE = re.compile(r"^uhu: (step|done|error)=(\S+) ?(.*)$", re.M)

POLL_S = 3.0
WAIT_S = 420.0  # both copies' work at its slowest: the settings, 7 MB erased, written and read back
GONE_S = 20.0  # the program ended without a last word and the camera still answers
LOOK_EVERY_MS = 5000
TRIAL_S = 2400.0  # three tries of ten minutes and their starts: by then the camera has decided
BACK_S = 420.0  # after a restart: silent for this long = «не повернулась»

STEPS = {
    "unpack": "Перевіряю прошивку на камері",
    "settings": "Зберігаю налаштування камери",
    "write": "Записую прошивку в запасну копію",
    "check": "Перевіряю записане",
}
TEXT = {
    "ask": "Перевіряю, чи камера може тримати дві копії прошивки. Вона перезапуститься…",
    "one-copy": "Ця камера не може тримати дві копії прошивки: оновлюю єдину, без запасної. Не вимикайте її живлення…",
    "lost": "Зв’язок із камерою зник. Вона дописує прошивку сама, станція чекає на неї. Не вимикайте її живлення…",
    "back": "Камера знову на зв’язку. Станція перевіряє, яка прошивка на ній запустилась…",
    "leave": "Повертаю камері одну копію прошивки. Вона перезапуститься…",
    "trial": "Камера перевіряє нову прошивку…",
    "failed": "Прошивку не оновлено: камера працює на попередній {version}.{why}",
    "not-back": "Камера не повернулась після оновлення. На землі вимкніть і знову ввімкніть її живлення: якщо нова "
    "прошивка не стартує, камера сама повернеться на попередню.",
    "undecided": "Камера ще не підтвердила нову прошивку{why}. Не літайте на ній: вона сама залишить нову або повернеться "
    "на попередню.",
}
# What a trial still waits for (uhupgrade: waits= / why=).
MISSING = {"agent": "не працюють служби камери", "video": "немає відео", "station": "камера не чує станцію"}
ERRORS = {
    "armed": "Дрон може бути в польоті: оновлювати прошивку можна лише на землі.",
    "unknown": "Польотник не відповідає камері, тож вона не знає, чи дрон на землі. Прошивка лишилась та сама. Спробуйте "
    "ще раз, коли польотник буде на зв’язку.",
    "older": "На камері вже новіша прошивка, ніж ставить станція. Оновіть станцію.",
    "board": "Ця прошивка для іншої плати, нічого не записано.",
    "busy": "Камера вже оновлюється. Зачекайте кілька хвилин і спробуйте ще раз.",
    "trial": "Камера ще перевіряє попереднє оновлення. Зачекайте кілька хвилин і спробуйте ще раз.",
    "room": "Камері не вистачає пам’яті для оновлення, нічого не записано. Спробуйте ще раз після її перезапуску.",
    "write": "Запасна копія прошивки не записалась, камера працює на попередній. Спробуйте ще раз.",
    "": "Камера не прийняла оновлення й працює на попередній прошивці. Спробуйте ще раз.",
}


# The question before «Оновити» and before the stock firmware says that the drone must stand on the ground, and the person
# pressed on: uhupgrade gets that answer along. It uses it only where no flight controller can be asked; one that can is
# asked by the camera itself, and its silence is no «not armed» (review 2026-12-25).
GROUND = "ground"


def tool_of(package: bytes) -> dict:
    """{"tool": the package's uhupgrade, "version": the image's own version} or {} (an image that knows one copy)."""
    try:
        with tarfile.open(fileobj=io.BytesIO(package), mode="r:*") as tar:
            files = {m.name.rsplit("/", 1)[-1]: m for m in tar.getmembers() if m.isfile()}
            if "uhupgrade" not in files or "uhversion" not in files:
                return {}
            tool = tar.extractfile(files["uhupgrade"]).read()
            version = tar.extractfile(files["uhversion"]).read().decode("ascii", "replace").strip()
    except (tarfile.TarError, OSError, EOFError):
        return {}
    return {"tool": tool, "version": version} if tool.startswith(b"#!/bin/sh") and version else {}


def parse(text) -> dict:
    """LOOK's answer: uhupgrade's own words (layout, state, slot, waits, why, able, …), «version», «up» (seconds),
    «fresh» (restarted since this station's last command)."""
    release, _, rest = str(text or "").partition(SPLIT)
    out = {k: v.strip() for k, sep, v in (line.strip().partition("=") for line in rest.splitlines()) if sep}
    out["version"] = firmware_pin.parse_release(release).get("UHYLIANT_VERSION", "")
    try:
        out["up"] = int(out.get("up", ""))
    except ValueError:
        out["up"] = None
    out["fresh"] = out.get("fresh") == "1"
    out.setdefault("layout", "")  # "ab", "one", "other"; "" = a firmware without uhupgrade
    out.setdefault("state", "")  # with two copies: "ok", "trial", "failed", "ready"
    return out


def look(session) -> dict:
    return parse(session.run(LOOK)[1])


def missing(words) -> str:
    """«немає відео, камера не чує станцію» from uhupgrade's words."""
    return ", ".join(MISSING[w] for w in str(words or "").split() if w in MISSING)


def short(version) -> str:
    return "v" + str(version or "").split("-")[0].removeprefix("v")


def copies_text(seen: dict) -> str:
    """«ПЗ камери»: the second copy in a few words; "" for a firmware that knows nothing of copies."""
    if seen.get("layout") == "ab":
        return "перевіряє нову версію" if seen.get("state") == "trial" else "є запасна копія"
    if seen.get("layout") in ("one", "other"):
        return "запасна копія буде з наступним оновленням" if seen.get("able") == "0" else "без запасної копії"
    return ""


def outcome(seen: dict, target: str, before: str) -> dict:
    """How an update to ``target`` stands on a camera that has restarted: {} not known, {"state": "trial" / "ok" /
    "failed"}."""
    version = seen.get("version", "")
    if not version:
        return {}
    if seen["layout"] == "ab":
        if seen["state"] == "trial":
            return {"state": "trial", "waits": missing(seen.get("waits"))}
        if version == target or (not target and seen["state"] == "ok"):
            return {"state": "ok"}
        why = missing(seen.get("why"))
        text = TEXT["failed"].format(version=short(version), why=f" Нова не запрацювала: {why}." if why else "")
        return {"state": "failed", "text": text, "to": seen.get("to", "")}
    if version == target:
        return {"state": "ok"}
    if version == before:  # the change to two copies did not work out: the old firmware came back
        return {"state": "failed", "text": TEXT["failed"].format(version=short(version), why=""), "to": target}
    return {}


def last_word(log) -> tuple[str, str, str]:
    """(kind, value, words) of the newest «uhu:» line; the last word of a run is «done» or «error»."""
    found = LINE.findall(str(log or ""))
    return found[-1] if found else ("", "", "")


def progress(log) -> dict:
    """{"text", "percent", "detail", "stage"} for the window, {} when the camera said no step yet."""
    kind, value, rest = last_word(log)
    if kind != "step":
        return {}
    percent = re.search(r"percent=(\d+)", rest)
    percent = min(100, int(percent.group(1))) if percent and value == "write" else -1
    return {"text": STEPS.get(value, STEPS["check"]), "percent": percent, "detail": "", "stage": value}


def look_after(session) -> dict:
    """look() at a camera that was lost during a command of uhupgrade; "refused": it ended with an error meanwhile (its
    log is gone after a restart), in words for the person."""
    seen = look(session)
    kind, value = "", ""
    if not seen["fresh"]:
        kind, value, _ = last_word(session.run(f"tail -n 5 {LOG} 2>/dev/null")[1])
    return dict(seen, refused=ERRORS.get(value, ERRORS[""]) if kind == "error" else "")


def run(session, command, live=lambda what: None, sleep=time.sleep, clock=time.monotonic) -> dict:
    """A long command of uhupgrade, followed by its log until its last word or until the camera restarts:
    {"done": "reboot" / "probe" / "one-copy"}, {"error": code} or {"gone": True, "stage", "percent"} (it went away
    without a word; the stage: its last step)."""
    session.run(f"rm -f {LOG}; ( {command} > {LOG} 2>&1 & ) >/dev/null 2>&1; true")
    started, quiet, seen, shown = clock(), None, None, {}
    while clock() - started < WAIT_S:
        sleep(POLL_S)
        try:
            _, log = session.run(f"tail -n 5 {LOG} 2>/dev/null")
        except Exception:  # noqa: BLE001 - the camera restarts; which copy came back is seen then
            return {"gone": True, "stage": shown.get("stage", ""), "percent": shown.get("percent", -1)}
        kind, value, words = last_word(log)
        if kind in ("done", "error"):
            return {kind: value, "words": words}
        now = progress(log)
        if now:
            shown = now
            live(shown)
        if log != seen:
            seen, quiet = log, clock()
        elif clock() - quiet >= GONE_S and session.run("kill -0 $(cat /tmp/uhupgrade.lock/pid) 2>/dev/null")[0] != 0:
            return {"error": "", "words": str(log or "").strip()[-200:]}
    return {"error": "", "words": "too long"}


class Install:
    """«Оновити» with two copies, one login of camera_reflash long. ``step`` answers what camera_reflash does next:
    None = this camera is updated in its one copy, as before."""

    def __init__(self, session, seen, tool, live=lambda what: None, sleep=time.sleep, clock=time.monotonic):
        self._session, self.seen, self._new = session, seen, tool
        self._live, self._sleep, self._clock = live, sleep, clock
        self.two = seen.get("layout") == "ab"
        self._answered = None  # asked(), as it was before this visit's step

    def able(self) -> bool:
        """May this camera have two copies? Read-only; a camera that cannot is told so («one-copy»)."""
        if self.two:
            return True
        self._session.put(SENT_TOOL, self._new["tool"], 0o755)
        answer = parse(SPLIT + "\n" + self._session.run(f"sh {SENT_TOOL} status 2>/dev/null")[1])
        return answer.get("able") == "0"

    def asked(self) -> bool:
        """The boot loader answered already that it can pick a copy (it is asked with one restart)."""
        self._answered = self.two or self._session.run(ASKED)[0] == 0
        return self._answered

    def step(self, package) -> dict | None:
        answered = self.asked() if self._answered is None else self._answered
        tool = OWN_TOOL if self.two else f"sh {SENT_TOOL}"
        said = run(self._session, f"{tool} install {package} {GROUND}", self._live, self._sleep, self._clock)
        copies = {"to": self._new["version"], "from": self.seen.get("version", "")}
        # The camera restarts right after its last word, so the word is often missed: before the loader has answered, the
        # only restart there is is the question's. "asks": should it have been the update all the same, camera_reflash
        # sees it by these when the camera is back.
        if said.get("done") == "probe" or said.get("gone") and not answered:
            return {"state": "again", "text": TEXT["ask"], "asks": copies}
        if said.get("gone") and (said["stage"] in ("", "unpack", "settings") or 0 <= said["percent"] < 100):
            return {"state": "lost", "text": TEXT["lost"], "copies": copies}  # too early for a restart: only the link
        if said.get("done") or said.get("gone"):
            return {"state": "rebooting", "copies": copies}
        if said["error"] == "cannot":
            return None
        return {"state": "failed", "text": ERRORS.get(said["error"], ERRORS[""])}


def leave(session, live=lambda what: None, sleep=time.sleep, clock=time.monotonic) -> dict:
    """One copy again, before the stock firmware (larger than a copy). The camera restarts once or twice."""
    said = run(session, f"{OWN_TOOL} leave {GROUND}", live, sleep, clock)
    if "error" in said:
        return {"state": "failed", "text": ERRORS.get(said["error"], ERRORS[""])}
    return {"state": "again", "text": TEXT["leave"]}


def failed_text(seen: dict, target: str) -> str:
    """A camera that went back by itself from the update to ``target``; "" for any other."""
    if seen.get("layout") != "ab" or seen.get("state") != "failed" or not target or seen.get("to") != target:
        return ""
    return outcome(seen, target, "").get("text", "")


def help_trial(session, seen, armed, me) -> None:
    """A trial start waits for a station's note about the arm state: written once, only when there is none. me: this
    station's id on the cameras (its note's own file)."""
    if seen.get("state") == "trial" and "station" in str(seen.get("waits", "")).split():
        session.run(f"{HAS_NOTE} || {{ {camera_guard.note_command(armed, me)}; }}")


class CopiesWatch(QObject):
    """Follows cameras on a trial start. ``stateFor(id)``: {} or {"state": "away" / "trial" / "ok" / "failed" /
    "not-back" / "undecided", "text"}."""

    changed = Signal()
    _seen = Signal(str, "QVariantMap")

    def __init__(
        self,
        logins,
        shell,
        host_for,
        armed=lambda: None,
        station=lambda: "0" * 16,
        run_async=True,
        clock=time.monotonic,
    ):
        super().__init__()
        self._logins, self._shell, self._host_for = logins, shell, host_for
        self._armed, self._station = armed, station
        self.follow = lambda device_id: None  # camera_agent.follow_trial: the camera's agent must hear a station
        self._run_async, self._clock = run_async, clock
        self._states: dict = {}
        self._last: dict = {}  # device id -> the newest answer of look()
        self._jobs: dict = {}  # device id -> {"to", "from", "since", "heard"}: watched until the camera has decided
        self._looking = False
        self._seen.connect(self._apply)
        self._timer = QTimer(self)
        self._timer.setInterval(LOOK_EVERY_MS)
        self._timer.timeout.connect(self.tick)

    @Slot(str, result="QVariantMap")
    def stateFor(self, device_id):
        return dict(self._states.get(str(device_id or ""), {}))

    def textFor(self, device_id) -> str:
        """For «ПЗ камери» («є запасна копія»)."""
        return copies_text(self._last.get(str(device_id or ""), {}))

    def failedFor(self, device_id, target) -> str:
        """The camera went back by itself from the update to ``target``: said, and its flight is free."""
        return failed_text(self._last.get(str(device_id or ""), {}), target)

    def blockFor(self, device_id) -> dict:
        """Why «▶» and ARM wait: only while the camera runs a firmware that has not proved itself."""
        state = self._states.get(str(device_id or ""), {})
        if state.get("state") in ("trial", "undecided"):
            return {"state": "trial", "text": state["text"], "problem": state["state"] == "undecided"}
        return {}

    def watch(self, device_id, target="", before=""):
        """After an update's restart: until the camera has decided."""
        now = self._clock()
        self._jobs[device_id] = {"to": target, "from": before, "since": now, "heard": now}
        self._put(device_id, {"state": "away", "text": ""})
        self._timer.start()

    def saw(self, device_id, seen):
        """Any look at a camera (camera_prepare): one found on a trial start is followed from here."""
        said = self.textFor(device_id)
        self._last[device_id] = dict(seen)
        if device_id in self._jobs:
            return
        if seen.get("state") == "trial":
            self.watch(device_id, seen.get("to", ""), seen.get("from", ""))
            self._jobs[device_id]["since"] -= seen["up"] or 0  # it restarted then, not now
            self._apply(device_id, dict(seen))
        elif self._states.pop(device_id, None) or said != self.textFor(device_id):
            self.changed.emit()

    def forget(self, device_id):
        """A new update of this camera begins."""
        self._jobs.pop(device_id, None)
        if self._states.pop(device_id, None):
            self.changed.emit()

    def _put(self, device_id, state):
        if self._states.get(device_id) != state:
            self._states[device_id] = state
            self.changed.emit()

    @Slot()
    def tick(self):
        if not self._jobs:
            self._timer.stop()
            self.follow("")
            return
        if self._looking:
            return
        self._looking = True
        jobs = [(device_id, self._host_for(device_id)) for device_id in self._jobs]
        armed, me = self._armed(), self._station()

        def work():
            for device_id, host in jobs:
                seen = {}
                try:
                    if host:

                        def ask(session):
                            seen = look(session)
                            help_trial(session, seen, armed, me)
                            return dict(seen, answer=True)

                        seen = camera_setup.with_camera(host, self._logins(device_id, host), self._shell, ask)
                except Exception:  # noqa: BLE001 - restarting: looked at again in a moment
                    seen = {}
                self._seen.emit(device_id, seen if seen.get("answer") else {})
            self._seen.emit("", {})

        if self._run_async:
            threading.Thread(target=work, name="camera-copies", daemon=True).start()
        else:
            work()

    def _apply(self, device_id, seen):
        if not device_id:
            self._looking = False
            return
        job = self._jobs.get(device_id)
        if job is None:
            return
        now, found = self._clock(), {}
        if seen:
            job["heard"] = now
            self._last[device_id] = dict(seen)
            # Not restarted yet: the answer of the time before the update. Not for ever: when the link was lost during a
            # write that failed, there is no restart to wait for.
            if seen["state"] == "trial" or seen["fresh"] or now - job["since"] >= WAIT_S:
                found = outcome(seen, job["to"], job["from"])
        state = found.get("state", "")
        if state == "trial":
            self.follow(device_id)
            waits = found["waits"]
            if now - job["since"] >= TRIAL_S:
                text = TEXT["undecided"].format(why=f" ({waits})" if waits else "")
                self._put(device_id, {"state": "undecided", "text": text})
                return
            self._put(device_id, {"state": "trial", "text": TEXT["trial"] + (f" Поки що {waits}." if waits else "")})
        elif state in ("ok", "failed"):
            self._jobs.pop(device_id, None)
            self._states.pop(device_id, None)  # said again even when the same: the text for «ПЗ камери» changed
            self._put(device_id, {k: v for k, v in found.items() if k in ("state", "text", "to")})
        elif now - job["heard"] >= BACK_S:
            self._put(device_id, {"state": "not-back", "text": TEXT["not-back"]})  # still looked for
