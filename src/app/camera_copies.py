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
import secrets
import tarfile
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal, Slot

import camera_guard
import camera_setup
import firmware_pin

OWN_TOOL = "/usr/bin/uhupgrade"  # the running image's: later it also checks the new image's signature
# On the camera every station has its own files (mine()) and every command its own log (new_log()): what another station
# starts at the same time never overwrites them, and its words are never read as the answer to this one.
SENT_TOOL = "/tmp/uh-upgrade"  # the package's, for a camera whose firmware has none yet
LOG = "/tmp/uh-copies.log"
SPLIT = "--uh-copies--"
# uhupgrade works right now (the rule of the camera's own scripts)
UPDATING = "{ [ -s /tmp/uhupgrade.lock/pid ] && kill -0 $(cat /tmp/uhupgrade.lock/pid) 2>/dev/null; }"


def mine(path: str, me: str) -> str:
    return f"{path}.{me}" if me else path


def new_log(me: str) -> str:
    return f"{LOG}.{me}-{secrets.token_hex(4)}"


def look_command(log="") -> str:
    """Read-only. An image without uhupgrade answers its version and uptime only. fresh=1: the camera has restarted since
    the command that wrote ``log`` (/tmp is RAM); no log named: whatever it says is of now. busy=1: an update runs."""
    fresh = f"[ -e {log} ] || echo fresh=1" if log else "echo fresh=1"
    return (
        f"{firmware_pin.RELEASE_COMMAND}; echo '{SPLIT}'; echo up=$(cut -d. -f1 /proc/uptime); {fresh}; "
        f"! {UPDATING} || echo busy=1; [ ! -x {OWN_TOOL} ] || {OWN_TOOL} status 2>/dev/null; true"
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
HEARD_S = 90.0  # a camera heard on its trial within this time was not flashed by wire meanwhile
BACK_S = 420.0  # after a restart: silent for this long = «не повернулась»

STEPS = {
    "unpack": "Перевіряю прошивку на камері",
    "settings": "Зберігаю налаштування камери",
    "write": "Записую прошивку в запасну копію",
    "check": "Перевіряю записане",
    # Also in the middle of a write that cannot stop: the drone took off, or the controller says nothing.
    "landing": "Камера чекає, поки польотник скаже, що дрон роззброєно, і тоді продовжить сама",
}
TEXT = {
    "ask": "Перевіряю, чи камера може тримати дві копії прошивки. Вона перезапуститься…",
    "one-copy": "Ця камера не може тримати дві копії прошивки: оновлюю єдину, без запасної. Не вимикайте її живлення…",
    "lost": "Зв’язок із камерою зник. Вона дописує прошивку сама, станція чекає на неї. Не вимикайте її живлення…",
    # Gone after its last block: it reads the copy back, or has said its last word unheard and restarts.
    "away": "Камера перевіряє записане або вже перезапускається. Станція чекає на неї. Не вимикайте її живлення…",
    "late": "Камера ще закінчує оновлення, станція чекає на неї. Не вимикайте її живлення…",
    "back": "Камера знову на зв’язку. Станція перевіряє, яка прошивка на ній запустилась…",
    "leave": "Повертаю камері одну копію прошивки. Вона перезапуститься…",
    "trial": "Камера перевіряє нову прошивку…",
    "failed": "Прошивку не оновлено: камера працює на попередній {version}.{why}",
    "not-back": "Камера не повернулась після оновлення, станція шукає її далі. Якщо нова прошивка не стартує, камера "
    "сама повернеться на попередню.",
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
    "board": "Ця прошивка для іншої плати, її не записано.",
    "busy": "Камера вже оновлюється. Зачекайте кілька хвилин і спробуйте ще раз.",
    "trial": "Камера ще перевіряє попереднє оновлення. Зачекайте кілька хвилин і спробуйте ще раз.",
    "room": "Камері не вистачає пам’яті для оновлення, прошивку не записано. Спробуйте ще раз після її перезапуску.",
    "write": "Запасна копія прошивки не записалась, камера працює на попередній. Спробуйте ще раз.",
    "": "Камера не прийняла оновлення й працює на попередній прошивці. Спробуйте ще раз.",
}


LEAVE_WRITE = "Камера не змогла прибрати запасну копію й працює на тій самій прошивці. Спробуйте ще раз."
# The question before «Оновити», «Додати» and the stock firmware says that the drone must stand on the ground, and the
# person pressed on: uhupgrade gets that answer along (ground=True, only from a window that said so). It uses it only where
# no flight controller can be asked; one that can is asked by the camera itself, and its silence is no «not armed» (review
# 2026-12-25).
GROUND = " ground"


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
    «fresh» (restarted since the command whose log was asked about), «busy» (an update runs)."""
    release, _, rest = str(text or "").partition(SPLIT)
    out = {k: v.strip() for k, sep, v in (line.strip().partition("=") for line in rest.splitlines()) if sep}
    out["version"] = firmware_pin.parse_release(release).get("UHYLIANT_VERSION", "")
    try:
        out["up"] = int(out.get("up", ""))
    except ValueError:
        out["up"] = None
    out["fresh"] = out.get("fresh") == "1"
    out["busy"] = out.get("busy") == "1"
    out.setdefault("layout", "")  # "ab", "one", "other"; "" = a firmware without uhupgrade
    out.setdefault("state", "")  # with two copies: "ok", "trial", "failed", "ready"
    return out


def look(session, log="") -> dict:
    return parse(session.run(look_command(log))[1])


def missing(words) -> str:
    """«немає відео, камера не чує станцію» from uhupgrade's words."""
    return ", ".join(MISSING[w] for w in str(words or "").split() if w in MISSING)


def short(version) -> str:
    return "v" + (firmware_pin.words(version) or str(version or "").split("-")[0].removeprefix("v"))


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


def look_after(session, log) -> dict:
    """look() at a camera that was left alone with the command that writes ``log``; "refused": it ended with an error
    meanwhile (the log is gone after a restart), in words for the person."""
    seen = look(session, log)
    kind, value = "", ""
    if log and not seen["fresh"]:
        kind, value, _ = last_word(session.run(f"tail -n 5 {log} 2>/dev/null")[1])
    return dict(seen, refused=ERRORS.get(value, ERRORS[""]) if kind == "error" else "")


def run(session, command, log, live=lambda what: None, sleep=time.sleep, clock=time.monotonic) -> dict:
    """A long command of uhupgrade, followed by its log until its last word or until the camera goes away:
    {"done": "reboot" / "probe" / "one-copy"}, {"error": code} or {"gone": True, "stage", "percent"}: no last word (the
    stage: its last step; "wrote": it was seen writing). Nobody knows then how it ends, and it may still write: also when only the answer to its
    start was lost. "late": the camera answers and the command still works after WAIT_S."""
    shown, wrote = {}, False

    def gone(**more):
        last = {"stage": shown.get("stage", ""), "percent": shown.get("percent", -1), "wrote": wrote}
        return dict(last, gone=True, **more)

    try:
        session.run(f"rm -f {log.rpartition('-')[0]}-*; ( {command} > {log} 2>&1 & ) >/dev/null 2>&1; true")
    except Exception:  # noqa: BLE001 - it may have started all the same
        return gone()
    started, quiet, seen = clock(), None, None
    while clock() - started < WAIT_S:
        sleep(POLL_S)
        try:
            _, said = session.run(f"tail -n 5 {log} 2>/dev/null")
            kind, value, words = last_word(said)
            wrote = wrote or any(k == "step" and v in ("write", "check") for k, v, _ in LINE.findall(str(said or "")))
            if kind in ("done", "error"):
                return {kind: value, "words": words}
            now = progress(said)
            if now:
                shown = now
                live(shown)
            if said != seen:
                seen, quiet = said, clock()
            elif clock() - quiet >= GONE_S and session.run(UPDATING)[0] != 0:
                return {"error": "", "words": str(said or "").strip()[-200:]}
        except Exception:  # noqa: BLE001 - the camera restarts, or only the link is gone: seen when it is back
            return gone()
    return gone(late=True)


class Install:
    """«Оновити» with two copies, one login of camera_reflash long. ``step`` answers what camera_reflash does next:
    None = this camera is updated in its one copy, as before. me: this station's id on the cameras (mine()). ground: the
    window that was pressed said that the drone must stand on the ground."""

    def __init__(
        self, session, seen, tool, live=lambda what: None, sleep=time.sleep, clock=time.monotonic, me="", *, ground
    ):
        self._session, self.seen, self._new = session, seen, tool
        self._live, self._sleep, self._clock = live, sleep, clock
        self._me, self._sent, self._ground = me, mine(SENT_TOOL, me), GROUND if ground else ""
        self.two = seen.get("layout") == "ab"
        self._answered = None  # asked(), as it was before this visit's step

    def able(self) -> bool:
        """May this camera have two copies? Read-only; a camera that cannot is told so («one-copy»)."""
        if self.two:
            return True
        self._session.put(self._sent, self._new["tool"], 0o755)
        answer = parse(SPLIT + "\n" + self._session.run(f"sh {self._sent} status 2>/dev/null")[1])
        return answer.get("able") == "0"

    def asked(self) -> bool:
        """The boot loader answered already that it can pick a copy (it is asked with one restart)."""
        self._answered = self.two or self._session.run(ASKED)[0] == 0
        return self._answered

    def step(self, package) -> dict | None:
        answered = self.asked() if self._answered is None else self._answered
        tool = OWN_TOOL if self.two else f"sh {self._sent}"
        log = new_log(self._me)
        said = run(self._session, f"{tool} install {package}{self._ground}", log, self._live, self._sleep, self._clock)
        copies = {"to": self._new["version"], "from": self.seen.get("version", "")}
        # The camera restarts right after its last word, so the word is often missed: before the loader has answered, the
        # only restart there is is the question's. "asks": should it have been the update all the same, camera_reflash
        # sees it by these when the camera is back.
        if said.get("done") == "probe" or said.get("gone") and not said.get("late") and not answered:
            wrote = bool(said.get("wrote"))  # no question: only an update does
            return {"state": "again", "text": TEXT["ask"], "asks": copies, "log": log, "wrote": wrote}
        if said.get("gone"):
            # Restarting is not known, only that it is away: camera_reflash waits until it answers.
            written = said["stage"] == "check" or said["percent"] == 100
            late = said.get("late") or said["stage"] == "landing"
            text = TEXT["late" if late else "away" if written else "lost"]
            return {"state": "lost", "text": text, "copies": copies, "log": log}
        if said.get("done"):
            return {"state": "rebooting", "copies": copies, "log": log}
        if said["error"] == "cannot":
            return None
        return {"state": "failed", "text": ERRORS.get(said["error"], ERRORS[""])}


def leave(session, live=lambda what: None, sleep=time.sleep, clock=time.monotonic, me="", *, ground) -> dict:
    """One copy again, before the stock firmware (larger than a copy). The camera restarts once or twice."""
    log = new_log(me)
    said = run(session, f"{OWN_TOOL} leave{GROUND if ground else ''}", log, live, sleep, clock)
    if "error" in said:
        words = LEAVE_WRITE if said["error"] == "write" else ERRORS.get(said["error"], ERRORS[""])
        return {"state": "failed", "text": words}
    return {"state": "again", "text": TEXT["leave"], "log": log}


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
        armed=lambda device_id: None,
        station=lambda: "0" * 16,
        run_async=True,
        clock=time.monotonic,
    ):
        super().__init__()
        self._logins, self._shell, self._host_for = logins, shell, host_for
        # armed(device id): the arm state of that camera's drone; None for any but the flown one (its note is «u»).
        self._armed, self._station = armed, station
        self.follow = lambda device_id: None  # camera_agent.follow_trial: the camera's agent must hear a station
        self._run_async, self._clock = run_async, clock
        self._states: dict = {}
        self._last: dict = {}  # device id -> the newest answer of look()
        self._jobs: dict = {}  # device id -> {"to", "from", "log", "since", "heard", "trial"}: until it has decided
        self._begun: set = set()  # an update runs (camera_reflash): what an earlier one ended with does not count
        self._failed: dict = {}  # device id -> {"to", "version", "text"}: an update that this station saw fail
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
        """The camera went back by itself from the update to ``target``: said, and its flight is free. Not while the
        next try is under way. A camera left with one copy (the change to two did not work out) tells nothing of it
        itself: this station remembers."""
        device_id = str(device_id or "")
        if device_id in self._begun or device_id in self._jobs:
            return ""
        last, own = self._last.get(device_id, {}), self._failed.get(device_id, {})
        own = own if own.get("to") == target and own.get("version") == last.get("version") else {}
        return failed_text(last, target) or own.get("text", "")

    def blockFor(self, device_id) -> dict:
        """Why «▶» and ARM wait: only while the camera runs a firmware that has not proved itself, or still writes."""
        state = self._states.get(str(device_id or ""), {})
        if state.get("state") in ("trial", "undecided") or state.get("state") == "away" and state["text"]:
            return {"state": "trial", "text": state["text"], "problem": state["state"] == "undecided"}
        return {}

    def watch(self, device_id, target="", before="", log=""):
        """After an update's restart: until the camera has decided. log: of the command that wrote it (run)."""
        now = self._clock()
        self._begun.discard(device_id)
        self._failed.pop(device_id, None)
        self._jobs[device_id] = {"to": target, "from": before, "log": log, "since": now, "heard": now}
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
        self._begun.add(device_id)
        self._jobs.pop(device_id, None)
        self._states.pop(device_id, None)
        self.changed.emit()

    def ended(self, device_id):
        """… and ended without a restart into a new firmware: what the camera said before counts again."""
        self._begun.discard(device_id)
        self.changed.emit()

    def on_trial_now(self, device_id) -> bool:
        """It said itself a moment ago that it runs a new firmware on trial."""
        heard = self._jobs.get(device_id, {}).get("trial")
        return heard is not None and self._clock() - heard <= HEARD_S

    def flashed_by_wire(self, device_id):
        """The adapter or the programmer wrote this camera anew: nothing known of its copies is true any more."""
        self._begun.discard(device_id)
        for known in (self._jobs, self._states, self._failed, self._last):
            known.pop(device_id, None)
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
        jobs = [(d, self._host_for(d), job["log"], self._armed(d)) for d, job in self._jobs.items()]
        me = self._station()

        def work():
            for device_id, host, log, armed in jobs:
                seen = {}
                try:
                    if host:

                        def ask(session, log=log, armed=armed):
                            seen = look(session, log)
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
            job["trial"] = now if seen["state"] == "trial" else None
            self._last[device_id] = dict(seen)
            # Not restarted yet: the answer of the time before the update. Not for ever: when the link was lost during a
            # write that failed, there is no restart to wait for.
            if seen.get("busy") and not seen["fresh"] and seen["state"] != "trial":
                self._put(device_id, {"state": "away", "text": TEXT["late"]})
                return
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
            if state == "failed" and job["to"]:
                self._failed[device_id] = {"to": job["to"], "version": seen["version"], "text": found["text"]}
            self._states.pop(device_id, None)  # said again even when the same: the text for «ПЗ камери» changed
            self._put(device_id, {k: v for k, v in found.items() if k in ("state", "text", "to")})
        elif now - job["heard"] >= BACK_S:
            self._put(device_id, {"state": "not-back", "text": TEXT["not-back"]})  # still looked for
