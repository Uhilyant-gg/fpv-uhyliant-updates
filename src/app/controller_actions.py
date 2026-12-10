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
  zone    up = «Зона» on (the camera's zoom window, a right click picks its target), down = off;
  zoneZoom a knob: the zone's zoom, ×2…×6.
"""

from __future__ import annotations

from pathlib import Path

from stick_order import StickOrder

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import flight_recorder
from controller_discovery import discover_controllers
from json_store import read_json, write_json_atomic


POLL_MS = 50
ZOOM_SPAN = 7  # the knob's 0…1 is the main video's zoom 1…8× (Main.qml: 1 + v * (maxFactor - 1))
LEARN_SECONDS = 10.0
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
    # owner 2026-12-10: optional channels for the camera's zone
    {"key": "zone", "name": "Зона", "kind": "switch", "hint": "вгору — зона увімкнена, вниз — вимкнена"},
    {"key": "zoneZoom", "name": "Зум зони", "kind": "axis", "hint": "крутилка або слайдер: ×2…×6"},
)
KEYS = tuple(a["key"] for a in ACTIONS)
AXES = tuple(a["key"] for a in ACTIONS if a["kind"] == "axis")
AXIS_NAMES = {"roll": "крен", "pitch": "тангаж", "yaw": "рискання", "throttle": "газ"}


def position(value: float, low: float, high: float) -> int:
    """0, 1 or 2 along the switch's learned travel."""
    if high <= low:
        return 0
    return max(0, min(2, round((value - low) / (high - low) * 2)))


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

    def __init__(self, source, path: Path, clock=None, poll_ms=POLL_MS, sticks=None):
        super().__init__()
        import time

        self._source = source
        self._path = Path(path)
        self._clock = clock or time.monotonic
        self._sticks = sticks or (lambda controller_id: {})
        self._config = self._load()
        self._order = StickOrder(self._load_sticks())
        self._raw_sticks = None  # the four sticks from our newer script (None: an older script or a joystick)
        self._active = False
        self._watching = 0
        self._feeding = False  # the camera agent passes the channels to the drone: keep reading them
        self._fresh_at = None  # when the radio last gave channels (the clock above)
        self._learning = None
        self._last = {}
        self._zoom_noted = None
        self._pending = {}
        self._values = []
        self._controller = None
        self._unit, self._via = "raw", ""
        self._message = ""
        self._timer = QTimer(self)
        self._timer.setInterval(poll_ms)
        self._timer.timeout.connect(self.poll)

    # -- storage ----------------------------------------------------------------
    def _load(self):
        data = read_json(self._path)
        if not isinstance(data, dict):
            return {}
        found = dict(data.get("actions") or {}) if isinstance(data.get("actions"), dict) else {}
        if "swap" in data:  # the file before the «Пульт» panel had only the swap switch
            found.setdefault("swap", data["swap"])
        out = {}
        for key, entry in found.items():
            try:
                if key in KEYS and isinstance(entry.get("channel"), int):
                    out[key] = {"channel": entry["channel"], "low": float(entry["low"]), "high": float(entry["high"])}
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        return out

    def _load_sticks(self) -> dict:
        data = read_json(self._path)
        found = data.get("sticks") if isinstance(data, dict) else None
        return found if isinstance(found, dict) else {}

    def _save(self):
        write_json_atomic(self._path, {"actions": self._config, "sticks": self._order.mapping})

    # -- the radio ----------------------------------------------------------------
    def _channels(self):
        found = discover_controllers(self._source, self._clock)
        for controller in found.get("controllers", []):
            if controller.get("connected") and controller.get("channels"):
                self._controller = controller.get("id")
                self._unit, self._via = controller.get("unit", "raw"), controller.get("via", "joystick")
                self._raw_sticks = controller.get("sticks")
                return controller["channels"]
        self._controller = None
        return None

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
                )
            )
        return rows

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

    @Property("QVariantList", notify=channelsChanged)
    def channelRoles(self):
        """What each channel is for: a stick's name, an action's name, or ""."""
        sticks = self._stick_channels()
        names = {e["channel"]: next(a["name"] for a in ACTIONS if a["key"] == k) for k, e in self._config.items()}
        return [sticks.get(i) or names.get(i, "") for i in range(len(self._values))]

    @Property("QVariantMap", notify=channelsChanged)
    def sticks(self):
        """Stick name → channel index (from the saved profile; AETR when there is none)."""
        found = {name: ch for ch, name in self._stick_channels().items()}
        return found or dict(AETR)

    @Property(bool, notify=channelsChanged)
    def sticksKnown(self):
        """False while our script is an older one (it sends no sticks): the panel asks to write the new one."""
        return self._via != "script" or self._raw_sticks is not None

    @Property(bool, notify=changed)
    def learning(self):
        return self._learning is not None

    @Property(str, notify=changed)
    def message(self):
        return self._message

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
        self._last, self._pending = {}, {}
        self._sync_timer()

    @Slot(bool)
    def setWatching(self, watching):
        """The «Пульт» panel is open: the channels are read for it."""
        self._watching = max(0, self._watching + (1 if watching else -1))
        self._sync_timer()

    @Slot(bool)
    def setFeeding(self, feeding):
        """The camera agent sends these channels to the drone: they are read all the time meanwhile."""
        self._feeding = bool(feeding)
        self._sync_timer()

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
        self._learning = {"key": key, "started": self._clock(), "lows": None, "highs": None, "samples": 0}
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
        name = next(a["name"] for a in ACTIONS if a["key"] == key)
        self._message = "Перемикання потоків пультом вимкнено" if key == "swap" else f"«{name}» пультом вимкнено"
        self.changed.emit()
        self.channelsChanged.emit()

    # -- polling ---------------------------------------------------------------------
    @Slot()
    def poll(self):
        channels = self._channels()
        values = [float(v) for v in channels] if channels is not None else []
        self._fresh_at = self._clock() if channels is not None else None
        if channels is not None and self._via == "script" and self._raw_sticks is not None:
            if self._order.feed(values, self._raw_sticks):
                self._save()
                self.channelsChanged.emit()
        if self._watching and values != self._values:
            self._values = values
            self.channelsChanged.emit()
        else:
            self._values = values
        if self._learning is not None:
            self._learn(channels)
            return
        if not self._active or channels is None:
            return
        for key, entry in self._config.items():
            if entry["channel"] < len(values):
                self._act(key, entry, values[entry["channel"]])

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
            if key not in self._last or abs(now - self._last[key]) >= 0.01:
                self._last[key] = now
                if key == "zoom":
                    self._note_zoom(entry, value, now)
                self.actionValue.emit(key, now)
            return
        now = position(value, entry["low"], entry["high"])
        if key not in self._last:
            self._last[key] = now
            return
        if now == self._last[key]:
            self._pending.pop(key, None)
            return
        pending, count = self._pending.get(key, (None, 0))
        count = count + 1 if pending == now else 1
        if count < STABLE_SAMPLES:
            self._pending[key] = (now, count)
            return
        self._last[key] = now
        self._pending.pop(key, None)
        if key == "swap":
            self.swapRequested.emit()
        self.actionRequested.emit(key, now)

    def _learn(self, channels):
        learn = self._learning
        key = learn["key"]
        if self._clock() - learn["started"] > LEARN_SECONDS:
            self._learning = None
            what = "Крутилку" if key in AXES else "Тумблер"
            self._message = f"{what} не помічено. Натисніть «Призначити» і перемкніть його ще раз."
            self._sync_timer()
            self.changed.emit()
            return
        if channels is None:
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
        other = next(
            (
                a["name"]
                for a in ACTIONS
                if a["key"] != key and self._config.get(a["key"], {}).get("channel") == channel
            ),
            None,
        )
        if stick:
            self._message = f"Канал {channel + 1} — це стік ({stick}). Стіком нічого не перемикаємо: оберіть тумблер."
        elif other:
            self._message = f"Канал {channel + 1} уже керує «{other}». Оберіть інший тумблер або спершу приберіть те."
        else:
            self._config[key] = {"channel": channel, "low": learn["lows"][channel], "high": learn["highs"][channel]}
            self._save()
            self._last.pop(key, None)
            name = next(a["name"] for a in ACTIONS if a["key"] == key)
            self._message = f"Потоки міняє канал {channel + 1}" if key == "swap" else f"«{name}» — канал {channel + 1}"
        self.changed.emit()
        self.channelsChanged.emit()
