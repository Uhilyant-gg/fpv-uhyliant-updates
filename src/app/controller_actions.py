"""Controller switches that act on the station in flight (owner, 2026-12-03: the «Пульт» panel).

The pilot does not pick a channel number: "Assign" waits for a switch (or a knob) to be flipped and takes
the channel that moved clearly while the others stayed. A stick channel is refused: a stick must never
switch anything. In flight every change of a switch's position is an action; a knob gives a 0…1 value.

Actions (Main.qml does them):
  swap    every flip swaps the main and the additional video;
  pip     up = the Кам 2 window shown, down = hidden («картинка в картинці»);
  ircut   up = night (the IR-cut filter out, black-and-white), down = day; a flip back and forth knocks a
          stuck filter loose;
  preset  a three-position switch: down «Авто», middle and up the presets in the menu's order;
  rec     up = recording, down = stopped;
  zoom    a knob: the main video's zoom, 1…8×;
  target  «Захват цілі», ONE three-position switch (owner 2026-12-15): middle = capture what is under the centre
          reticle and hold it (an edge, on ENTERING the middle), up = release / capture off, down = neutral (changes
          nothing). New target: up or down → middle. The right click works in any steady position; every MOVE of
          the switch wins over the last click (owner 2026-12-16, second decision: the mouse was blocked in the middle
          and up, «права кнопка все одно не робить захват»).

The flight controller's own ARM and flight-mode switches (fc_switches, read from it) are never taken: «Призначити» refuses
them and an action already on one is taken off once, with a line saying so (owner 2026-12-10, «Пульт» item 2). One switch
on two actions is shown with a one-click fix; «Призначити» on a switch another action has offers to move it (item 8).

The actions and the stick order belong to the radio they were made on (bench 2026-12-28: channel 9 of a new radio started the
action of the old one): the file keeps them by the name our script gives (controller_serial.radio_name). Another radio has its
own or none; one that does not say who it is (an older script, a joystick) starts nothing, and «Пульт» says why. What was
saved before that has no radio and is dropped. The file: radio_records.
"""

from __future__ import annotations

import collections
from pathlib import Path

from stick_order import StickOrder

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import flight_recorder
import radio_records
from controller_discovery import discover_controllers


POLL_MS = 50
STICK_TRAIL_S = 2.5  # the sticks remembered for stick_axes (its window and a little more)
AGE_STEP_S = 5  # one chart point = this many seconds
AGE_SPAN_S = 900  # 15 minutes
SHOW_EVERY_S = 0.1  # the open «Пульт» panel follows the channels this often at most
RADIO_GONE_S = 1.0  # the radio gave no channels this long: its capture switch no longer holds a camera's target
ZOOM_SPAN = 7  # the knob's 0…1 is the main video's zoom 1…8× (Main.qml: 1 + v * (maxFactor - 1))
# A knob takes the zoom only once the pilot turns it (owner, 2.1.25: «при заході в політ камера зумиться автоматично на
# 1.5»): its resting value at the flight's start (a channel idle at 1500 on a knob learnt 1462…2012 is ≈1,5×) is not a
# zoom. It must move this much of its travel from where it rested first.
KNOB_WAKE = 0.05
# «Призначити» listens until a switch moves or the pilot presses «Скасувати» (owner 2026-12-15 on the drone: 10 s were
# too short when someone else holds the radio; maximum automation).
NAME_WAIT_S = 0.5  # the script says which radio it is with every frame: not said this long = it does not say it
STABLE_SAMPLES = 2  # a new position counts after it holds for this many samples

ACTIONS = (
    {
        "key": "swap",
        "name": "Поміняти потоки місцями",
        "kind": "switch",
        "hint": "кожне перемикання міняє основне і додаткове відео (з USB-камерою на дроні — її і камеру дрона)",
    },
    {
        "key": "pip",
        "name": "Картинка в картинці",
        "kind": "switch",
        "hint": "вгору — вікно «Кам 2» видно, вниз — сховано (з USB-камерою на дроні — її мала картинка)",
    },
    {
        "key": "ircut",
        "name": "Шторка: день / ніч",
        "kind": "switch",
        "hint": "вгору — ніч (чорно-біле), вниз — день; клацнути туди-назад — розклинити шторку",
    },
    {
        "key": "preset",
        "name": "Пресет відео «Кам 1»",
        "kind": "switch",
        "hint": "трипозиційний: вниз «Авто», середина й верх — пресети з меню",
    },
    {"key": "rec", "name": "Запис", "kind": "switch", "hint": "вгору — пише, вниз — зупинено"},
    {"key": "zoom", "name": "Зум основного відео", "kind": "axis", "hint": "крутилка або слайдер: 1…8×"},
    {
        "key": "target",
        "name": "Захват цілі",
        "kind": "switch",
        "hint": "трипозиційний: середина — захопити ціль під прицілом і тримати, вгору — відпустити (захват вимкнено), "
        "вниз — нічого не змінює; нова ціль — знову в середину",
    },
)
KEYS = tuple(a["key"] for a in ACTIONS)
AXES = tuple(a["key"] for a in ACTIONS if a["kind"] == "axis")
AXIS_NAMES = {"roll": "крен", "pitch": "тангаж", "yaw": "рискання", "throttle": "газ"}
NAMES = {a["key"]: a["name"] for a in ACTIONS}
WORDS = ("вниз", "посередині", "вгору")
# What each switch's position does, for the live position beside it (owner 2026-12-10, «Пульт» item 7).
EFFECTS = {
    "pip": {0: "сховано", 2: "видно"},
    "ircut": {0: "день", 2: "ніч"},
    "preset": {0: "«Авто»", 1: "пресет 1", 2: "пресет 2"},
    "rec": {0: "не пише", 2: "пише"},
    "target": {0: "нейтрально", 1: "захват", 2: "захват вимкнено"},
}


def target_steps(prev: int, now: int) -> list[str]:
    """What the «Захват цілі» switch does going prev → now (0 down, 1 middle, 2 up; owner 2026-12-15): ENTERING the
    middle captures (an edge; from down or from up), up releases, down is neutral (changes nothing)."""
    if now == prev:
        return []
    if now == 1:
        return ["capture"]
    if now == 2:
        return ["release"]
    return []


def live_text(key: str, entry: dict, value: float) -> str:
    """The assigned switch's position now, in words, with what it does («вгору · пише»); a knob's value («2,5×»)."""
    if key in AXES:
        f = fraction(value, entry["low"], entry["high"])
        x = 1 + f * ZOOM_SPAN
        return f"{x:.1f}×".replace(".", ",")
    pos = position(value, entry["low"], entry["high"])
    effect = EFFECTS.get(key, {}).get(pos)
    return WORDS[pos] + (" · " + effect if effect else "")


def find_conflicts(config: dict) -> list[dict]:
    """Channels that carry more than one action: [{channel, keys, names}] in the actions' order."""
    by_channel: dict[int, list[str]] = {}
    for a in ACTIONS:
        entry = config.get(a["key"])
        if entry:
            by_channel.setdefault(entry["channel"], []).append(a["key"])
    return [
        {"channel": ch, "keys": keys, "names": [NAMES[k] for k in keys]}
        for ch, keys in sorted(by_channel.items())
        if len(keys) > 1
    ]


def channels_text(n: int) -> str:
    """«1 канал», «4 канали», «16 каналів»."""
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} канал"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} канали"
    return f"{n} каналів"


def status_line(
    via: str, count: int, sticks_known: bool, agent: dict, conflicts: int = 0, diagnosis: dict | None = None
) -> dict:
    """«Пульт»'s one line at the top (owner 2026-12-10, item 3): {text, level "ok"|"warn"|"bad"}. ``agent``: present and
    state = cameraAgent.state ({text, level}: the controls over IP, on by themselves — no switch). ``diagnosis``: where
    the radio's USB port is lost (controller_serial.diagnosis_text): the exact step for the pilot, also when a gamepad is
    read meanwhile. ``note`` (no fault): a second radio or a flight controller is on USB, which one is used."""
    from controller_serial import diagnosis_text

    diagnosis = diagnosis or {}
    port, others = diagnosis.get("port") or "", diagnosis.get("others") or []
    if not via:
        problem = diagnosis_text(diagnosis) or "підключіть його USB-кабелем і виберіть на ньому «USB Serial (VCP)»"
        return {"text": "✗ Пульт не видно — " + problem, "level": "bad", "problem": problem, "note": ""}
    parts = ["✓ Пульт: наш скрипт" if via == "script" else "✓ Пульт: як джойстик", channels_text(count)]
    agent = agent or {}
    problem, level = "", "ok"
    if via == "joystick":
        problem, level = f"видно лише {channels_text(count)} — поставте наш скрипт («Як поставити скрипт»)", "warn"
        if port and diagnosis.get("stage") != "ok":
            problem = "працює лише джойстик, ним дроном не керують; " + diagnosis_text(diagnosis)
    elif agent.get("present"):
        state = agent.get("state") or {}
        text = "керування дроном: " + str(state.get("text") or "—")
        if state.get("level") in ("warn", "bad"):
            problem, level = text, state["level"]
        else:
            parts.append(text)
    if not problem:
        if not sticks_known:
            problem, level = "на пульті старий скрипт — підключіть пульт як флешку, станція запише сама", "warn"
        elif conflicts:
            problem, level = "один тумблер на дві дії — виправте нижче", "warn"
    if level != "ok":
        parts[0] = parts[0].replace("✓ ", "⚠ " if level == "warn" else "✗ ")
    note = ""
    if via == "script" and others:
        what = "ще один пристрій" if len(others) == 1 else "ще пристрої"
        note = f"Пульт читаю з {port}. На {', '.join(others)} {what} (пульт або польотник), станція їх не використовує."
        if len(others) == 1:
            note = note.replace("станція їх", "станція його")
    text = " · ".join(parts) + (" — " + problem if problem else "")
    return {"text": text, "level": level, "problem": problem, "note": note}


def position(value: float, low: float, high: float) -> int:
    """0 (down), 1 (middle) or 2 (up) along the switch's learned travel. EdgeTX/OpenTX give a switch pushed UP
    −100 % = the LOW end (988 µs) and down +100 % (2012 µs): the drone, 2.1.26 — the owner's K9 up read 988 and the
    station called it «вниз», so «вгору — відпустити» was his switch down."""
    if high <= low:
        return 0
    return 2 - max(0, min(2, round((value - low) / (high - low) * 2)))


def switch_travel(key: str, low: float, high: float) -> tuple[float, float]:
    """A switch's whole travel, symmetric round the radio's centre (µs 1500, −1…1 → 0, WinMM 0…65535 → 32767.5).
    The drone, 2.1.25: «Призначити» ended at the first clear move (down → middle), the target switch was learnt as
    988…1500, so its middle read as «up» (release) and a capture never came. A knob keeps the travel it was shown."""
    low, high = float(low), float(high)
    if key in AXES:
        return low, high
    if all(900 <= v <= 2100 for v in (low, high)):
        centre = 1500.0
    elif all(-1.0 <= v <= 1.0 for v in (low, high)):
        centre = 0.0
    else:
        centre = 32767.5
    half = max(centre - low, high - centre)
    return centre - half, centre + half


def fraction(value: float, low: float, high: float) -> float:
    """0…1 along a knob's learned travel."""
    if high <= low:
        return 0.0
    return max(0.0, min(1.0, (value - low) / (high - low)))


def pick_moved_channel(lows: list[float], highs: list[float]) -> int | None:
    """The channel that clearly moved while the others stayed, else None."""
    spans = [h - lo for lo, h in zip(lows, highs)]
    if not spans:
        return None
    best = max(range(len(spans)), key=lambda i: spans[i])
    scale = max(abs(lows[best]), abs(highs[best]), 1e-9)
    others = sorted(spans[:best] + spans[best + 1 :], reverse=True)
    if spans[best] < 0.25 * scale or (others and others[0] * 3 > spans[best]):
        return None
    return best


def to_us(values: list[float]) -> list[int]:
    """Channels as the radio shows them, 1000…2000. The scale is the whole frame's: WinMM gives 0…65535,
    some sources −1…1 or 1000…2000 already."""
    vals = [float(v) for v in values]
    if not vals:
        return []
    if all(-1.0 <= v <= 1.0 for v in vals):
        return [int(round(1500 + v * 500)) for v in vals]
    if all(900 <= v <= 2100 for v in vals):
        return [int(round(v)) for v in vals]
    return [int(round(1000 + max(0.0, min(65535.0, v)) / 65535 * 1000)) for v in vals]


# The usual order of the sticks on the radio's channels (EdgeTX default; Betaflight/ArduPilot default too).
AETR = {"крен": 0, "тангаж": 1, "газ": 2, "рискання": 3}


class ControllerActions(QObject):
    changed = Signal()
    channelsChanged = Signal()
    swapRequested = Signal()
    actionRequested = Signal(str, int)  # a switch's action and its new position 0/1/2
    actionValue = Signal(str, float)  # a knob's action and its 0…1 value
    targetPosChanged = Signal()
    ageChanged = Signal()  # the history of the commands' age at the drone grew by a point (every STEP_S seconds)
    targetStep = Signal(str)  # «Захват цілі»: "release" / "capture" (target_steps), in order

    def __init__(self, source, path: Path, clock=None, poll_ms=POLL_MS, sticks=None):
        super().__init__()
        import time

        self._source = source
        self._path = Path(path)
        self._clock = clock or time.monotonic
        self._sticks = sticks or (lambda controller_id: {})
        self._generation = radio_records.generation  # the cloud's changes of the file seen so far
        self._radios, self._written = {}, {}  # radio → its record; the actions of self._radio as they are on the disk
        self._unwritten = {}  # radio → its changes the disk refused (full)
        self._radio = self._read_file()  # the one used last
        self._dropped = radio_records.old_actions(self._path)  # actions of an older station, without a radio
        self._config, self._order = self._record()  # of self._radio, "" = the radio is not known: nothing acts
        self._said = None  # which radio the last look saw
        self._mine = False  # the radio read now has said that it is self._radio
        self._silent_since = None  # a radio gives channels since then and does not say which one it is
        self._why = ""  # _unknown() as the windows were told it last
        self._raw_sticks = None  # the four sticks from our newer script (None: an older script or a joystick)
        self._stick_trail = collections.deque()  # (when, the four sticks) of the last seconds (stick_axes)
        self._active = False
        self._watching = 0
        self._feeding = False  # the camera agent passes the channels to the drone: keep reading them
        self._fresh_at = None  # when the radio last gave channels (the clock above)
        self._frames = collections.deque()  # when the radio's last frames came (the rate in «Пульт»)
        self._live = None  # (channels, when) of our radio script as the last poll saw them (a plain source)
        self._learning = None
        self._last = {}
        self._resting = {}  # a knob's value when first read, until it is turned (KNOB_WAKE)
        self._zoom_noted = None
        self._pending = {}
        self._values = []
        self._shown = []  # the channels the open panel was last told about
        self._shown_at = None
        self._controller = None
        self._unit, self._via = "raw", ""
        self._message = ""
        self._fc = None  # channel → the controller's own use of it (fc_switches); None = its setup not known
        self._target_pos = None  # the capture switch's position now (0/1/2), None = not assigned / not read
        self._age = collections.deque(
            maxlen=AGE_SPAN_S
        )  # (age of the commands at the drone ms | None, no link) per second
        self._age_total = 0
        self._age_state = ""
        self._failsafes = 0  # how many times the drone went into its failsafe since the station started
        self._armed = None  # the flight controller's ARM now (None: not known)
        self._flight_mode = ""  # the flight controller's mode now (its telemetry), "" = not known
        self._diag_shown = None  # the radio's USB diagnosis the open panel last drew
        self._offer = None  # «Призначити» found a switch another action has: {key, channel, low, high, other}
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.poll)

    # -- storage ----------------------------------------------------------------
    @staticmethod
    def _load_actions(found) -> dict:
        found = found if isinstance(found, dict) else {}
        out = {}
        for key, entry in found.items():
            try:
                if key in KEYS and isinstance(entry.get("channel"), int):
                    low, high = switch_travel(key, entry["low"], entry["high"])
                    out[key] = {"channel": entry["channel"], "low": low, "high": high}
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        return out

    def _read_file(self):
        """The records as they are on the disk now; what cannot be read now leaves the ones read before."""
        try:
            self._radios, last = radio_records.load(self._path)
            return last
        except OSError as error:
            flight_recorder.event("remote-unread", f"Дії пульта не прочитано: {error}")
            return ""

    def _record(self):
        """(the radio's actions, its stick order): the disk's, and over them what could not be written there."""
        record = self._radios.get(self._radio) or {}
        self._written = self._load_actions(record.get("actions"))
        config = {**self._written, **self._unwritten.get(self._radio, {})}
        return {key: entry for key, entry in config.items() if entry}, StickOrder(record.get("sticks"))

    def _save(self):
        """What has changed in this radio's actions, each on its own. A disk that refuses it stops nothing: the actions
        work on, the pilot is told and the next change writes this one too."""
        if not self._radio:
            return  # nobody's: kept nowhere
        changes = {k: self._config.get(k) for k in KEYS if self._config.get(k) != self._written.get(k)}
        self._unwritten.pop(self._radio, None)
        if not changes:
            return
        if self._write(radio_records.change, self._radio, changes):
            self._read_file()  # as it is now: also the reserve when it cannot be read later
            self._written = dict(self._config)
        else:
            self._unwritten[self._radio] = changes

    def _write(self, how, *what) -> bool:
        try:
            how(self._path, *what)
            return True
        except OSError as error:
            flight_recorder.event("remote-unsaved", f"Дії пульта не записано на диск: {error}")
            return False

    def _look_again(self):
        """The cloud brought actions assigned on another PC: taken without a restart, also for the radio plugged in now."""
        self._generation = radio_records.generation
        self._read_file()
        config, _order = self._record()
        if self._radio and config != self._config:
            self._take_radio(self._radio)

    # -- which radio it is ------------------------------------------------------------
    def _note_radio(self, seen):
        """After every look: the actions of the radio that is read now, none while it has not said which one it is."""
        self._find_radio(seen)
        why = self._unknown()
        if why != self._why:  # it comes and goes by the time alone
            self._why = why
            self.changed.emit()

    def _find_radio(self, seen):
        before, self._mine = self._mine, False
        if self._generation != radio_records.generation:
            self._look_again()
        if not seen:
            self._silent_since = None
            if not self._radio and self._order.mapping:
                self._order = StickOrder()  # the next radio without a name may be another one
            return
        if self._said:
            self._silent_since = None
            if self._said != self._radio:
                self._take_radio(self._said)
            elif not before:
                self._drop_fc_switches()  # they may have become the controller's while this radio was away
            self._mine = True
            return
        now = self._clock()
        if self._silent_since is None:
            self._silent_since = now
        if self._radio and (self._via != "script" or now - self._silent_since >= NAME_WAIT_S):
            self._take_radio("")
        elif self._unknown() and self._learning is not None:
            self.learn(self._learning["key"])  # begun before the radio came: refused, with the reason

    def _take_radio(self, name):
        self._radio = name
        self._read_file()
        self._config, self._order = self._record()
        self._last, self._pending, self._resting, self._offer = {}, {}, {}, None
        self._set_target_pos(None)
        self._message = ""
        if self._learning is not None and (self._learning["lows"] is not None or not name):
            self._learning = None  # begun on another radio
            self._sync_timer()
        if name and self._dropped:
            self._dropped = False
            self._message = "Дії, призначені раніше, прибрано: станція не записувала, на якому пульті їх призначено. Призначте їх ще раз."
        self._drop_fc_switches()  # before anything of the disk: it must not depend on it
        if name:
            self._write(radio_records.used, name)
        self.changed.emit()
        self.channelsChanged.emit()

    def _unknown(self) -> str:
        """Why nothing acts: the radio that is read now does not say which one it is ("" = it does, or none is read)."""
        if self._radio or self._silent_since is None:
            return ""
        if self._via != "script":
            return "Дії станції не працюють: пульт підключено як джойстик, і станція не знає, який це пульт. Для пульта EdgeTX відкрийте «Як налаштувати пульт»."
        if self._clock() - self._silent_since < NAME_WAIT_S:
            return ""
        return (
            "Дії станції не працюють: станція не знає, який це пульт. Відкрийте «Як налаштувати пульт» і підключіть його "
            "як флешку, станція оновить скрипт сама."
        )

    # -- the radio ----------------------------------------------------------------
    def _channels(self):
        found = discover_controllers(self._source, self._clock)
        for controller in found.get("controllers", []):
            if controller.get("connected") and controller.get("channels"):
                self._controller = controller.get("id")
                self._unit, self._via = controller.get("unit", "raw"), controller.get("via", "joystick")
                self._raw_sticks, self._said = controller.get("sticks"), controller.get("radio")
                return controller["channels"]
        self._controller = self._said = None
        return None

    def throttleChannel(self) -> int | None:
        """The radio's own throttle channel (index), learned from its sticks; None = no radio through our script."""
        if self._via != "script":
            return None
        return next((ch for ch, name in self._stick_channels().items() if name == "газ"), None)

    def throttleUnknown(self) -> str:
        """Why throttleChannel is not surely this radio's, with what to do ("" = it is learned): another radio's order is
        still here, the script is too old to send the sticks, or the throttle has not moved yet."""
        if self._radio and not self._mine:
            return "Станція ще впізнає пульт: зачекайте секунду."
        if self._via != "script" or "газ" in self._order.mapping:
            return ""
        if self._raw_sticks is None:
            return (
                "На пульті старий скрипт, і станція не знає, на якому каналі газ. Підключіть пульт як флешку, станція "
                "оновить скрипт сама."
            )
        return (
            "Станція ще не знає, на якому каналі газ у цього пульта: кілька разів швидко порухайте газ вгору-вниз, "
            "потім виставте його як у дрона."
        )

    def _stick_channels(self) -> dict[int, str]:
        """Channel → stick name. Through our script: learned from the sticks the script sends (stick_order; owner,
        2026-12-08: his radio is RETA, no choice to make), AETR until a stick has moved; as a joystick: the saved
        profile."""
        if self._via == "script":
            return {ch: name for name, ch in self._order.channels().items()}
        try:
            mapping = self._sticks(self._controller) or {}
        except Exception:  # a broken profile file must not stop the switches
            return {}
        return {
            int(entry["channel"]): AXIS_NAMES.get(axis, axis)
            for axis, entry in mapping.items()
            if isinstance(entry, dict) and "channel" in entry
        }

    # -- QML: the panel -------------------------------------------------------------
    def _text(self, key):
        if self._learning is not None and self._learning["key"] == key:
            if key == "target":
                return "Натисніть/перемкніть тумблер захвату…"
            return "Покрутіть крутилку до упору туди й назад…" if key in AXES else "Перемкніть тумблер…"
        entry = self._config.get(key)
        return f"канал {entry['channel'] + 1}" if entry else "не призначено"

    @Property("QVariantList", notify=changed)
    def actions(self):
        rows = []
        for a in ACTIONS:
            entry = self._config.get(a["key"])
            rows.append(
                dict(
                    a,
                    text=self._text(a["key"]),
                    assigned=entry is not None,
                    channel=entry["channel"] if entry else -1,
                    learning=self._learning is not None and self._learning["key"] == a["key"],
                    fc=self._fc_name(entry["channel"]) if entry else "",
                )
            )
        return rows

    def _fc_name(self, channel) -> str:
        found = (self._fc or {}).get(channel)
        return found["name"] if found else ""

    # -- the flight controller's own switches ----------------------------------------------
    @Slot("QVariantMap")
    def noteFcTelemetry(self, telemetry):
        """The controller's telemetry: its ARM / mode switches (fc_switches) as it tells them. Kept while its data go
        stale (it is its setup); an action found on such a switch is taken off, said once."""
        mode = str((telemetry or {}).get("flightMode") or "").strip()
        if mode != self._flight_mode:
            self._flight_mode = mode
            self.changed.emit()
        armed = (telemetry or {}).get("armed")
        armed = armed if isinstance(armed, bool) else None
        if armed != self._armed:
            self._armed = armed
            self.changed.emit()
        found = (telemetry or {}).get("fcSwitches")
        if not isinstance(found, list):
            return
        fc = {}
        for item in found:
            try:
                fc[int(item["channel"])] = {
                    "name": str(item.get("name") or ""),
                    "kind": str(item.get("kind") or "other"),
                    "block": bool(item.get("block")),
                }
            except (KeyError, TypeError, ValueError):
                continue
        if fc == self._fc:
            return
        self._fc = fc
        self._drop_fc_switches()
        self.changed.emit()
        self.channelsChanged.emit()

    def _drop_fc_switches(self):
        """An action of this radio on a switch that is the controller's own ARM / modes is taken off, said once. Only of
        the radio that is read now: one that is away may fly another drone, from another PC."""
        if not self._radio or self._said != self._radio:
            return
        fc, taken = self._fc or {}, []
        for key in KEYS:
            entry = self._config.get(key)
            if entry and fc.get(entry["channel"], {}).get("block"):
                taken.append((key, entry["channel"]))
        for key, _ch in taken:
            self._config.pop(key, None)
            self._last.pop(key, None)
        if taken:
            self._save()
            said = "; ".join(
                f"канал {ch + 1} — {fc[ch]['name']} польотника, «{NAMES[key]}» з нього прибрано" for key, ch in taken
            )
            self._message = said[0].upper() + said[1:] + ". Призначте інший тумблер."
            flight_recorder.event("remote-unassigned", self._message)

    @Property(str, notify=changed)
    def flightMode(self):
        """The flight controller's mode now («ANGLE»), "" when its telemetry does not say."""
        return self._flight_mode

    @Slot("QVariantMap", result="QVariantList")
    def checkSteps(self, agent):
        """The «Пульт» card's live checks (controller_serial.radio_steps): USB → data → the drone."""
        from controller_serial import radio_steps

        return radio_steps(self.via, self._diagnosis(), dict(agent or {}))

    @Slot()
    def recheck(self):
        """«Перевірити пульт»: look for the radio again now (read-only; nothing goes to the drone)."""
        again = getattr(self._source, "recheck", None)
        if callable(again):
            try:
                again()
            except Exception:  # noqa: BLE001
                pass
        self.poll()
        self._diag_shown = None
        self._note_diagnosis()

    def _diagnosis(self):
        find = getattr(self._source, "diagnosis", None)
        try:
            return find() if callable(find) else None
        except Exception:  # noqa: BLE001
            return None

    @Property(bool, notify=changed)
    def fcKnown(self):
        """The controller told which switches are its ARM / modes (else «Пульт» keeps its text warning)."""
        return self._fc is not None

    @Property("QVariantList", notify=changed)
    def fcSwitches(self):
        """«К5 = ARM» for the panel: [{channel, name, block}]."""
        return [dict(v, channel=ch) for ch, v in sorted((self._fc or {}).items())]

    # -- one switch, two actions -------------------------------------------------------------
    @Property("QVariantList", notify=changed)
    def conflicts(self):
        return find_conflicts(self._config)

    @Slot(int)
    def fixConflict(self, channel):
        """Keep the first action on this switch, take it off the others."""
        for found in find_conflicts(self._config):
            if found["channel"] == channel:
                for key in found["keys"][1:]:
                    self._config.pop(key, None)
                    self._last.pop(key, None)
                self._save()
                self._message = f"Канал {channel + 1} тепер лише «{found['names'][0]}»"
                self.changed.emit()
                self.channelsChanged.emit()
                return

    @Property("QVariantMap", notify=changed)
    def offer(self):
        """«Призначити» met a switch another action has: {key, name, channel, other} (empty = none)."""
        if not self._offer:
            return {}
        o = self._offer
        return {"key": o["key"], "name": NAMES[o["key"]], "channel": o["channel"], "other": NAMES[o["other"]]}

    @Slot()
    def acceptOffer(self):
        """Move the switch from the other action to this one."""
        o, self._offer = self._offer, None
        if not o:
            return
        self._config.pop(o["other"], None)
        self._last.pop(o["other"], None)
        self._config[o["key"]] = {"channel": o["channel"], "low": o["low"], "high": o["high"]}
        self._last.pop(o["key"], None)
        self._save()
        self._message = f"«{NAMES[o['key']]}» — канал {o['channel'] + 1}; з «{NAMES[o['other']]}» прибрано"
        self.changed.emit()
        self.channelsChanged.emit()

    @Slot()
    def declineOffer(self):
        if self._offer:
            self._offer = None
            self._message = ""
            self.changed.emit()

    @Property(str, notify=targetPosChanged)
    def targetPosition(self):
        """The radio's capture switch now for the «Захват цілі» tile: «вгору · ціль + зона» ("" = no such switch)."""
        if self._target_pos is None or "target" not in self._config:
            return ""
        return WORDS[self._target_pos] + " · " + EFFECTS["target"][self._target_pos]

    @Slot(result=bool)
    def switchHoldsCapture(self):
        """The radio's capture switch stands in the middle («захват») and the radio is heard: a target the camera still
        holds at flight start / a reconnect is the switch's, kept and shown (camera_zone reconcile)."""
        if not self._mine or "target" not in self._config or self._target_pos != 1:
            return False
        age = self.channelsAge()
        return age is not None and age <= RADIO_GONE_S

    def _set_target_pos(self, pos):
        if pos != self._target_pos:
            self._target_pos = pos
            self.targetPosChanged.emit()

    # -- live positions + the status line ---------------------------------------------------
    @Property("QVariantMap", notify=channelsChanged)
    def live(self):
        """Assigned action → its switch's position now in words (while the panel reads the channels)."""
        out = {}
        for key, entry in self._config.items():
            if entry["channel"] < len(self._values):
                out[key] = live_text(key, entry, self._values[entry["channel"]])
        return out

    @Property("QVariantMap", notify=channelsChanged)
    def livePos(self):
        """Assigned switch action → its position now, 0 (down) / 1 (middle) / 2 (up); a knob's action is left out."""
        out = {}
        for key, entry in self._config.items():
            if key not in AXES and entry["channel"] < len(self._values):
                out[key] = position(self._values[entry["channel"]], entry["low"], entry["high"])
        return out

    @Property(int, notify=channelsChanged)
    def updateHz(self):
        """How often the radio gives a new set of channels, per second (0 = not known)."""
        frames = self._frames
        if len(frames) < 2 or frames[-1] <= frames[0]:
            return 0
        return int(round((len(frames) - 1) / (frames[-1] - frames[0])))

    def _note_frame(self, channels):
        """Remember when the radio's frame changed (its own stamp from the reader; a plain source: each look)."""
        if channels is None:
            self._frames.clear()
            return
        stamp = None
        latest = getattr(self._source, "latest", None)
        if callable(latest):
            for device in latest()[1]:
                if device.get("via") == "script" and isinstance(device.get("frameAt"), (int, float)):
                    stamp = float(device["frameAt"])
        else:
            stamp = self._clock()
        if stamp is None or (self._frames and stamp <= self._frames[-1]):
            return
        self._frames.append(stamp)
        while self._frames and stamp - self._frames[0] > 2.0:
            self._frames.popleft()

    @Property(str, notify=changed)
    def armState(self):
        """The flight controller's ARM now: "armed", "disarmed" or "" (not known)."""
        return "" if self._armed is None else ("armed" if self._armed else "disarmed")

    # -- the age of the commands at the drone, 15 minutes (the «Пульт» chart) ----------------------
    @Slot("QVariantMap")
    def noteLink(self, link):
        """One second of the control link (cameraAgent.link, ageMs; its state «failsafe» counted): the open «Пульт» window
        calls this from a 1 s timer. Cheap: a few numbers, the bucketing is lazy."""
        link = dict(link or {})
        age = link.get("ageMs")
        on = bool(link.get("on"))
        up = on and isinstance(age, (int, float))
        # Controls off on purpose (the home screen, the drone's own radio): nothing is lost, an empty stretch of the
        # chart, not a red one (bench 2.1.46).
        self._age.append((float(age) if up else None, on and not up))
        self._age_total += 1
        state = str(link.get("state") or "")
        if state == "failsafe" and self._age_state != "failsafe":
            self._failsafes += 1
        self._age_state = state
        if self._age_total % AGE_STEP_S == 0:
            self.ageChanged.emit()

    @Property("QVariantMap", notify=ageChanged)
    def ageHistory(self):
        """{values, lost, step, span}: the commands' age at the drone in `step`-second points, newest last (like link_watch)."""
        from link_watch import bucketed

        samples = {"delay": [a for a, _lost in self._age], "lost": [lost for _a, lost in self._age], "loss": []}
        out = bucketed(samples, AGE_STEP_S, self._age_total)
        return {"values": out["delay"], "lost": out["lost"], "step": AGE_STEP_S, "span": AGE_SPAN_S}

    @Property(int, notify=ageChanged)
    def failsafeCount(self):
        return self._failsafes

    @Slot("QVariantMap", result="QVariantMap")
    def statusLine(self, agent):
        return status_line(
            self.via, len(self._values), self.sticksKnown, dict(agent or {}), len(self.conflicts), self._diagnosis()
        )

    @Property("QVariantList", notify=channelsChanged)
    def channels(self):
        """The radio's channels now, 1000…2000, while the panel is open."""
        if self._unit == "us":
            return [int(round(v)) for v in self._values]
        return to_us(self._values)

    @Property(str, notify=channelsChanged)
    def via(self):
        """How the channels come: "script" (all, as the radio has them), "joystick" (6 axes) or ""."""
        return self._via if self._values else ""

    def radio_port(self) -> str:
        """The radio's USB port while its channels come through our script («COM19»), else ""."""
        find = getattr(self._source, "diagnosis", None)
        diag = find() if callable(find) and self.via == "script" else None
        return str(diag.get("port") or "") if diag and diag.get("stage") == "ok" else ""

    @Property("QVariantList", notify=channelsChanged)
    def channelRoles(self):
        """What each channel is for: a stick's name, an action's name, or ""."""
        sticks = self._stick_channels()
        names = {e["channel"]: NAMES[k] for k, e in self._config.items()}
        fc = {ch: v["name"] + " · польотник" for ch, v in (self._fc or {}).items()}
        return [sticks.get(i) or fc.get(i) or names.get(i, "") for i in range(len(self._values))]

    @Property("QVariantList", notify=channelsChanged)
    def channelFc(self):
        """Per channel: the controller's own use of it («ARM», «режими польоту»), "" for none."""
        return [self._fc_name(i) for i in range(len(self._values))]

    @Property("QVariantMap", notify=channelsChanged)
    def sticks(self):
        """Stick name → channel index (from the saved profile; AETR when there is none)."""
        found = {name: ch for ch, name in self._stick_channels().items()}
        return found or dict(AETR)

    @Property(bool, notify=channelsChanged)
    def sticksKnown(self):
        """False while our script is an older one (it sends no sticks or not which radio it is): the panel asks to write
        the new one."""
        return self._via != "script" or (self._raw_sticks is not None and not self._unknown())

    @Property(bool, notify=changed)
    def radioNameless(self):
        """The radio that is read now does not say which one it is (message says why): the way to the script is offered."""
        return self._unknown() != ""

    @Property(bool, notify=changed)
    def learning(self):
        return self._learning is not None

    @Property(str, notify=changed)
    def message(self):
        text = self._message or self._unknown()
        if self._radio in self._unwritten:
            text = (text.rstrip(".") + ". " if text else "") + (
                "Не вдалося записати це на диск: після перезапуску станції призначте ще раз. Перевірте місце на диску."
            )
        return text

    @Slot(str, result=str)
    def textFor(self, key):
        return self._text(key)

    # The swap switch's old names (ControllerPanel and its tests).
    @Property(str, notify=changed)
    def swapText(self):
        if self._learning is not None and self._learning["key"] == "swap":
            return "Перемкніть тумблер, яким міняти потоки…"
        return self._text("swap")

    @Property(bool, notify=changed)
    def assigned(self):
        return "swap" in self._config

    @Slot()
    def learnSwap(self):
        self.learn("swap")

    @Slot()
    def clearSwap(self):
        self.clear("swap")

    @Slot(bool)
    def setActive(self, active):
        """In flight the switches are watched; elsewhere only while the panel is open or assigning."""
        self._active = bool(active)
        self._last, self._pending, self._resting = {}, {}, {}
        self._set_target_pos(None)
        self._sync_timer()

    @Slot(bool)
    def setWatching(self, watching):
        """The «Пульт» panel or the instructions are open: the channels are read for them, and the radio's port is looked
        at again sooner (controller_serial.WATCHED_SKIP_S)."""
        self._watch(max(0, self._watching + (1 if watching else -1)))

    def shutdown(self):
        """The station quits, a window may be open still: its look at the other USB ports ends (nothing is waited for)."""
        self._watch(0)
        stop = getattr(self._source, "stopListing", None)
        if callable(stop):
            stop()

    def _watch(self, windows):
        before, self._watching = self._watching, windows
        tell = getattr(self._source, "setWatched", None)
        if callable(tell) and bool(before) != bool(self._watching):
            tell(self._watching > 0)
        self._sync_timer()

    @Slot(bool)
    def setFeeding(self, feeding):
        """The camera agent sends these channels to the drone: they are read all the time meanwhile."""
        self._feeding = bool(feeding)
        self._sync_timer()

    def liveChannels(self):
        """(the radio script's channels in µs, how many seconds old) for the drone, or None; ANY thread, never waits.

        The camera agent's own control thread asks this, not ``channels``: those follow this object's poll on the
        screen's thread, and a busy screen held the drone's controls with it (bench 2026-12-10, ctrlAge 983 ms)."""
        latest = getattr(self._source, "latest", None)
        if not callable(latest):  # a plain source (tests): what the screen's poll saw last
            seen = self._live
            if seen is None or not self._timer.isActive():
                return None
            return list(seen[0]), max(0.0, self._clock() - seen[1])
        at, devices = latest()
        if at is None:
            return None
        for device in devices:
            channels = device.get("channels")
            if device.get("via") == "script" and channels:
                frame_at = device.get("frameAt")
                seen = frame_at if isinstance(frame_at, (int, float)) else at
                return [float(v) for v in channels], max(0.0, self._clock() - seen)
        return None

    def channelsAge(self):
        """Seconds since the radio last gave channels; None = never, or not read any more."""
        if self._fresh_at is None or not self._timer.isActive():
            return None
        return max(0.0, self._clock() - self._fresh_at)

    def _sync_timer(self):
        if self._active or self._watching or self._feeding or self._learning is not None:
            self._timer.start()
        else:
            self._timer.stop()

    @Slot(str)
    def learn(self, key):
        if key not in KEYS:
            return
        if self._unknown():  # no radio to keep it for
            self._learning, self._offer, self._message = None, None, ""
            self._sync_timer()
            self.changed.emit()
            return
        self._learning = {"key": key, "started": self._clock(), "lows": None, "highs": None, "samples": 0}
        self._offer = None
        self._message = ""
        self._sync_timer()
        self.changed.emit()

    @Slot()
    def cancelLearning(self):
        self._learning = None
        self._message = ""
        self._sync_timer()
        self.changed.emit()

    @Slot(str)
    def clear(self, key):
        if self._config.pop(key, None) is None:
            return
        self._save()
        self._last.pop(key, None)
        if key == "target":
            self._set_target_pos(None)
        name = next(a["name"] for a in ACTIONS if a["key"] == key)
        self._message = "Перемикання потоків пультом вимкнено" if key == "swap" else f"«{name}» пультом вимкнено"
        self.changed.emit()
        self.channelsChanged.emit()

    # -- polling ---------------------------------------------------------------------
    @Slot()
    def poll(self):
        channels = self._channels()
        self._note_frame(channels)
        values = [float(v) for v in channels] if channels is not None else []
        self._fresh_at = self._clock() if channels is not None else None
        self._note_radio(channels is not None)
        self._live = (values, self._fresh_at) if channels is not None and self._via == "script" else None
        if channels is not None and self._via == "script" and self._raw_sticks is not None:
            if (self._mine or not self._radio) and self._order.feed(values, self._raw_sticks):
                if self._radio:
                    self._write(radio_records.learned, self._radio, self._order.mapping)
                self.channelsChanged.emit()
        self._note_sticks(channels is not None)
        self._values = values
        if self._watching:
            self._note_diagnosis()
        if self._watching and values != self._shown:
            # The open «Пульт» panel redraws ≤10×/s, not at every look (20×/s): each redraw re-reads ~10 properties
            # on the screen's thread (bench 2026-12-10: a 0.5-s screen stall in this emit while the sticks moved).
            now = self._clock()
            if self._shown_at is None or not values or now - self._shown_at >= SHOW_EVERY_S or now < self._shown_at:
                self._shown, self._shown_at = list(values), now
                self.channelsChanged.emit()
        if self._learning is not None:
            self._learn(channels)
            return
        if not self._active or not self._mine:
            return
        for key, entry in self._config.items():
            if entry["channel"] < len(values):
                self._act(key, entry, values[entry["channel"]])

    def _note_sticks(self, seen):
        now = self._clock()
        if not seen or self._via != "script" or self._raw_sticks is None:
            self._stick_trail.clear()  # another radio may come: its sticks are looked at anew
            return
        self._stick_trail.append((now, tuple(self._raw_sticks)))
        while self._stick_trail and not 0 <= now - self._stick_trail[0][0] <= STICK_TRAIL_S:
            self._stick_trail.popleft()

    def stickTrail(self):
        """[(age s, крен, тангаж, газ, рискання as our script names them)] of the last seconds: which stick moves alone
        (stick_axes). Empty: no radio, a joystick, an older script."""
        now = self._clock()
        return [(now - at, sticks) for at, sticks in self._stick_trail]

    def _note_diagnosis(self):
        """The «Пульт» card redraws when the step where the radio is lost changes (port found / busy / silent…), also
        beside a gamepad, or when a second radio comes or goes."""
        diag = self._diagnosis()
        if diag != self._diag_shown:
            self._diag_shown = diag
            self.channelsChanged.emit()

    def _note_zoom(self, entry, value, now):
        """The remote's knob moved the main video's zoom: in the flight's record, so a zoom that changed by itself
        (Тести 2.1.3: 1,5× → 1× while «Чіткість відео» was switched; an idle channel at 1500 is ≈1,5× on a knob
        learnt 1462…2012) shows where it came from. Only steps of 5 % of the knob's travel, not its jitter."""
        if self._zoom_noted is not None and abs(now - self._zoom_noted) < 0.05:
            return
        self._zoom_noted = now
        flight_recorder.event(
            "remote-zoom",
            f"Пульт, канал {entry['channel'] + 1}: зум {1 + now * ZOOM_SPAN:.1f}×".replace(".", ","),
            channel=entry["channel"] + 1,
            value=round(float(value)),
        )

    def _act(self, key, entry, value):
        if key in AXES:
            now = fraction(value, entry["low"], entry["high"])
            if key not in self._last:
                self._last[key] = self._resting[key] = now  # where it rests at the start: not a zoom yet
                return
            if key in self._resting:
                if abs(now - self._resting[key]) < KNOB_WAKE:
                    return
                del self._resting[key]
            if abs(now - self._last[key]) >= 0.01:
                self._last[key] = now
                if key == "zoom":
                    self._note_zoom(entry, value, now)
                self.actionValue.emit(key, now)
            return
        now = position(value, entry["low"], entry["high"])
        if key not in self._last:
            self._last[key] = now
            if key == "target":
                self._set_target_pos(now)
            return
        if now == self._last[key]:
            self._pending.pop(key, None)
            return
        pending, count = self._pending.get(key, (None, 0))
        count = count + 1 if pending == now else 1
        if count < STABLE_SAMPLES:
            self._pending[key] = (now, count)
            return
        previous = self._last[key]
        self._last[key] = now
        self._pending.pop(key, None)
        if key == "target":
            self._set_target_pos(now)
            for step in target_steps(previous, now):
                self.targetStep.emit(step)
        if key == "swap":
            self.swapRequested.emit()
        self.actionRequested.emit(key, now)

    def _learn(self, channels):
        learn = self._learning
        key = learn["key"]
        if channels is None or not self._mine:
            return
        values = [float(v) for v in channels]
        if learn["lows"] is None or len(learn["lows"]) != len(values):
            learn["lows"], learn["highs"] = list(values), list(values)
        learn["lows"] = [min(a, b) for a, b in zip(learn["lows"], values)]
        learn["highs"] = [max(a, b) for a, b in zip(learn["highs"], values)]
        learn["samples"] += 1
        channel = pick_moved_channel(learn["lows"], learn["highs"])
        if channel is None or learn["samples"] < 4:
            return
        self._learning = None
        self._sync_timer()
        stick = self._stick_channels().get(channel)
        fc = (self._fc or {}).get(channel)
        other = next(
            (a["key"] for a in ACTIONS if a["key"] != key and self._config.get(a["key"], {}).get("channel") == channel),
            None,
        )
        if stick:
            self._message = f"Канал {channel + 1} — це стік ({stick}). Стіком нічого не перемикаємо: оберіть тумблер."
        elif fc and fc["block"]:
            self._message = (
                f"Канал {channel + 1} — {fc['name']} польотника. Таким тумблером станція нічого не перемикає "
                "(разом з дією ви б армили дрон чи міняли режим): оберіть інший."
            )
        elif other:
            low, high = switch_travel(key, learn["lows"][channel], learn["highs"][channel])
            self._offer = {"key": key, "channel": channel, "low": low, "high": high, "other": other}
            self._message = f"Канал {channel + 1} уже керує «{NAMES[other]}»."
        else:
            low, high = switch_travel(key, learn["lows"][channel], learn["highs"][channel])
            self._config[key] = {"channel": channel, "low": low, "high": high}
            self._save()
            self._last.pop(key, None)
            name = next(a["name"] for a in ACTIONS if a["key"] == key)
            self._message = f"Потоки міняє канал {channel + 1}" if key == "swap" else f"«{name}» — канал {channel + 1}"
            if fc:
                self._message += f" (на польотнику цей тумблер ще й «{fc['name']}»)"
        self.changed.emit()
        self.channelsChanged.emit()
