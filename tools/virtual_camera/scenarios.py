"""«Сценарії»: what the station's flight screen can switch on the virtual camera (owner, 2026-12-05: the real
simulation is the virtual camera). Each one changes the camera, its link or its flight controller for real, so
the station's map, OSD, alerts and «Зв’язок» react as they would in a flight.

    сценарій flight          switch on      сценарій flight вимк     switch off
GET /vcam/state carries the catalogue with what is on ("scenarios").
"""

from __future__ import annotations

import threading
import time

from . import fakefc, rootfs

OUTAGE_S = 10.0
POWER_CUT_S = 20.0
NORMAL_TEMP = "48.5"
HOT_TEMP = "90"

# key, words on the button, what it does (the button's hint)
CATALOGUE = (
    ("flight", "Політ", "дрон злітає й літає колом 300 м навколо дому на 60 м"),
    ("videoLoss", "Втрати відео 5 %", "кожен двадцятий пакет відео губиться"),
    ("outage", "Обрив зв’язку 10 с", "ні відео, ні керування 10 секунд, потім зв’язок повертається"),
    ("delay", "Затримка 300 мс", "відео й керування приходять на 300 мс пізніше"),
    ("controlLoss", "Втрати керування 20 %", "кожен п’ятий кадр керування губиться"),
    ("battery", "Батарея сідає", "батарея розряджається за 2 хвилини"),
    ("noGps", "Немає GPS", "польотник втрачає супутники"),
    ("far", "Далеко від дому", "коло зсувається на 3,4 км від дому"),
    ("failsafe", "Failsafe", "польотник сам повертається додому (RTL) і сідає"),
    ("disarm", "Мотори вимкнулись", "дисарм у повітрі: дрон падає"),
    ("hot", "Перегрів камери", "чип камери 90 °C"),
    ("powerCut", "Камера вимкнулась", "живлення камери зникає на 20 секунд"),
)
KEYS = tuple(key for key, _, _ in CATALOGUE)
OFF_WORDS = ("вимк", "вимкнути", "off", "0", "ні")


class Scenarios:
    def __init__(self, camera):
        self.camera = camera
        self.on: dict[str, float] = {}  # key -> since (monotonic)
        self._lock = threading.Lock()

    def describe(self) -> list[dict]:
        with self._lock:
            on = dict(self.on)
        now = time.monotonic()
        return [
            {
                "key": key,
                "label": label,
                "hint": hint,
                "on": key in on,
                "forS": round(now - on[key]) if key in on else 0,
            }
            for key, label, hint in CATALOGUE
        ]

    def set(self, key: str, on: bool) -> str:
        if key not in KEYS:
            raise ValueError(f"немає такого сценарію: {key} (є: {', '.join(KEYS)})")
        with self._lock:
            was = key in self.on
            if on and not was:
                self.on[key] = time.monotonic()
            elif not on:
                self.on.pop(key, None)
        if on == was:
            return self._said(key, on)
        if key in fakefc.FLIGHT_KEYS:
            self.camera.fc.set(key, on)
        elif key in ("videoLoss", "outage", "delay", "controlLoss"):
            self._links()
            if key == "outage" and on:
                self._later(OUTAGE_S, key, lambda: self.set(key, False))
        elif key == "hot":
            path = rootfs.inside(self.camera.root, rootfs.TEMP_FILE)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text((HOT_TEMP if on else NORMAL_TEMP) + "\n")
        elif key == "powerCut":
            if on:
                threading.Thread(target=self.camera.power_off, name="scenario-power", daemon=True).start()
                self._later(POWER_CUT_S, key, lambda: self.set(key, False))
            else:
                threading.Thread(target=self.camera.power_on, name="scenario-power", daemon=True).start()
        self.camera._event("scenario", f"{key} {'on' if on else 'off'}")
        return self._said(key, on)

    def clear(self) -> str:
        for key in list(self.on):
            self.set(key, False)
        return "Усі сценарії вимкнено."

    def _links(self):
        on = self.on
        cut = "outage" in on
        self.camera.video_link.set(100 if cut else 5 if "videoLoss" in on else 0, 300 if "delay" in on else 0)
        self.camera.control_link.set(100 if cut else 20 if "controlLoss" in on else 0, 300 if "delay" in on else 0)

    def _later(self, seconds, key, action):
        since = self.on.get(key)

        def run():
            time.sleep(seconds)
            if self.on.get(key) == since:  # still the same switching on
                action()

        threading.Thread(target=run, name=f"scenario-{key}", daemon=True).start()

    @staticmethod
    def _said(key, on):
        label = dict((k, w) for k, w, _ in CATALOGUE)[key]
        return f"Сценарій «{label}»: " + ("увімкнено" if on else "вимкнено")


def command(scenarios: Scenarios, words: list[str]) -> str:
    """`сценарій` (list) · `сценарій <key> [вимк]` · `сценарій усі вимк`."""
    if not words:
        return "\n".join(
            f"{'●' if s['on'] else '○'} {s['key']:12} {s['label']} — {s['hint']}" for s in scenarios.describe()
        )
    key = words[0]
    off = len(words) > 1 and words[1].lower() in OFF_WORDS
    if key.lower() in ("усі", "all"):
        return scenarios.clear()
    match = next((k for k in KEYS if k.lower() == key.lower()), key)
    return scenarios.set(match, not off)
