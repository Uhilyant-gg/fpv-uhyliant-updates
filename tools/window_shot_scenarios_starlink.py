"""The «Starlink» mockup's sample data (docs/design/windows-concept/3-starlink-full.html) as a fake dish for tools/window_shots.py."""

from __future__ import annotations

import math


def wave(n, base, amp, shift):
    return [base + amp * math.sin(i * 0.7 + shift) + amp * 0.6 * math.sin(i * 1.9 + shift * 2) for i in range(n)]


def stretch(points, n=180):
    return [round(points[min(len(points) - 1, i * len(points) // n)], 1) for i in range(n)]


def sky(size=30):
    """Mostly clear sky, a blocked patch and a weak edge, the way the dish's map looks after a flight."""
    cells = []
    for y in range(size):
        for x in range(size):
            dx, dy = x + 0.5 - size / 2, y + 0.5 - size / 2
            d = math.hypot(dx, dy) / (size / 2)
            if d > 1:
                cells.append(-1.0)
            elif dx > 4 and dy > 5 and d > 0.55:
                cells.append(0.1 if dx > 6 else 0.5)
            elif d > 0.93 and dx < -2 and dy < 0:
                cells.append(-1.0)
            else:
                cells.append(0.95)
    return {"rows": size, "cols": size, "snr": cells, "frame": 0}


def starlink():
    quality = [min(100, round(v)) for v in stretch(wave(30, 98, 2, 3))]
    action = {"busy": False, "locked": False, "danger": False, "result": "", "reason": "", "hint": "", "state": ""}
    actions = [
        {
            **action,
            "key": "reboot",
            "title": "Перезавантажити антену",
            "kind": "button",
            "button": "Перезавантажити",
            "danger": True,
        },
        {**action, "key": "speed", "title": "Тест швидкості", "kind": "button", "button": "Почати"},
        {**action, "key": "deferral", "title": "Відкладати оновлення на 3 дні", "kind": "toggle", "value": False},
        {**action, "key": "rf", "title": "Тиша в ефірі (антена не передає)", "kind": "toggle", "value": False},
    ]
    status = {
        "stateText": "на зв’язку",
        "latencyMs": 26,
        "dropPct": 0.1,
        "downMbps": 48.0,
        "upMbps": 9.0,
        "obstructedPct": 2.0,
        "currentlyObstructed": False,
        "alerts": [],
        "gpsValid": True,
        "gpsSats": 14,
        "elevationDeg": 82.0,
        "tiltDeg": 8.0,
        "dishPitchDeg": 3.0,
        "dishRollDeg": -2.0,
        "snrAboveNoise": True,
        "snrPersistentlyLow": False,
        "softwareUpdateText": "оновлень немає",
        "softwareUpdateState": 0,
        "updateRequiresReboot": False,
        "ethSpeedMbps": 1000,
        "software": "2026.12.03.mr48211",
    }
    details = {
        "side": "drone",
        "sideText": "Starlink на дроні",
        "hardware": "mini1_prod2",
        "software": "2026.12.03.mr48211",
        "dishId": "ut01…a9f3",
        "bootcount": 3,
        "uptimeS": 2 * 3600 + 14 * 60,
        "speedLimited": "",
        "notes": [],
        "config": {
            "snowMelt": "авто",
            "updateHour": 4,
            "updateDeferral": False,
            "powerSave": False,
            "powerSaveFrom": "00:00",
            "powerSaveMinutes": 0,
            "autoOffNoPower": False,
            "autoOffNoPowerS": 0,
            "autoOffNoSats": False,
            "autoOffNoSatsS": 0,
        },
        "power": {"nowW": 32, "avgW": 32, "maxW": 36, "minutes": 15, "series": []},
        "selfTest": "passed",
        "selfTestText": "пройдена",
    }
    return {
        "context": {
            "devicesModel": {"props": {"activeId": "c1", "activeName": "CDA2F2"}},
            "telemetryRuntime": {"props": {"fields": {"connected": True, "health": "ok", "armed": False}}},
            "flightAlerts": {"props": {"telemetrySeen": True}},
            "starlinkDish": {
                "props": {
                    "available": True,
                    "reason": "",
                    "lastOutageCause": "",
                    "status": status,
                    "details": details,
                    "ground": {"available": False, "same": False, "reason": "", "status": {}, "read": False},
                    "position": {"lat": 50.4501, "lon": 30.5234, "alt": 182.0, "sigmaM": 5.0},
                    "mount": {"angle": 35, "source": "manual", "autoAngle": -1, "samples": 0, "needed": 40},
                    "droneHeading": 265.0,
                    "dishHeading": 300.0,
                    "skyMap": sky(),
                    "skyReset": {},
                    "quality": {"pct": 100, "series": []},
                    "chartHistory": {
                        "quality": quality,
                        "latency": stretch(wave(30, 26, 4, 1)),
                        "down": stretch(wave(30, 48, 8, 4)),
                        "power": stretch(wave(30, 32, 3, 2)),
                        "lost": [False] * 180,
                        "step": 5,
                        "span": 900,
                    },
                    "flightOutages": 0,
                    "clients": [],
                    "clientsReason": "",
                    "events": [
                        {
                            "time": "12:40:00",
                            "text": "якість 100 % · обривів немає",
                            "seconds": 0.0,
                            "ongoing": False,
                            "kind": "info",
                            "side": "Starlink",
                            "at": 3.0,
                        },
                        {
                            "time": "11:58:00",
                            "text": "антена на зв’язку · шукала супутник 40 с",
                            "seconds": 0.0,
                            "ongoing": False,
                            "kind": "info",
                            "side": "Starlink",
                            "at": 2.0,
                        },
                        {
                            "time": "11:57:00",
                            "text": "увімкнулась",
                            "seconds": 0.0,
                            "ongoing": False,
                            "kind": "info",
                            "side": "Starlink",
                            "at": 1.0,
                        },
                    ],
                    "safety": {"blocked": False, "text": "", "progress": 0},
                    "control": {
                        "targets": [{"side": "drone"}],
                        "target": "drone",
                        "targetText": "антена на дроні",
                        "actions": actions,
                    },
                },
                "slots": {
                    "refreshSkyMap": [[], None, None],
                    "setMenuOpen": [["bool"], None, None],
                    "setMountAngle": [["int"], None, None],
                    "clearMountAngle": [[], None, None],
                },
            },
        },
        "init": "",
    }


SCENARIOS = {"starlink": starlink}
