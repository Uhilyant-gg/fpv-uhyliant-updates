"""The «Обладнання» mockup's sample data (docs/design/windows-concept, 2026-12-15) as fake station runtimes for
tools/window_shots.py: windows `hardware` and `hardware-expanded`."""

from __future__ import annotations

from window_shot_scenarios import stretch

PANEL_INIT = (
    "video: ({streamId: 's1', state: 'playing', width: 1280, height: 720}); decoder: 'gpu'; "
    "telemetry: ({connected: true, provider: 'MSP', flightMode: 'ANGLE', batteryVoltage: 48.2, cellVoltage: 4.02, cellCount: 12, "
    "gpsFix: 3, satellites: 14, current: 22.0})"
)


def hardware_context():
    temp = [58 + i * 0.75 for i in range(30)]
    cell = [4.2 - i * 0.006 for i in range(30)]
    return {
        "devicesModel": {"props": {"activeId": "c1", "activeName": "CDA2F2"}},
        "connectionsRuntime": {
            "props": {
                "selected": {},
                "statuses": {},
                "types": [],
                "ipv6": {},
                "cameraFacts": {"c1": {"version": "2.1.26", "firmware": "Uhiles", "variant": "uhyliant"}},
            }
        },
        "linkMonitor": {"props": {"fps": 30, "lost": False, "lostSeconds": 0, "frameSize": "1280×720", "held": False}},
        "linkDoctor": {
            "props": {
                "details": {"codec": "H.265", "hasStream": True, "kbps": 4300},
                "code": "ok",
                "text": "",
                "level": "ok",
                "advice": [],
            }
        },
        "cameraFeatures": {
            "props": {
                "features": {"health": {"videoService": True, "tempC": 80, "cpuBusy": 96, "load": 1.2}, "usb": {}},
                "softwareText": "Uhiles 2.1.26 · перевірена",
                "softwareUpdate": False,
                "healthText": "відеосервіс працює · чип 80 °C · процесор 96 %",
                "usbText": "",
            }
        },
        "cameraAgent": {
            "props": {
                "agentText": "працює · відповідь 12 мс",
                "enabled": False,
                "state": {},
                "report": {},
                "stuckText": "",
            },
            "slots": {
                "numbersFor": [
                    ["str", "var"],
                    "map",
                    {"tempC": 80, "cpu": 96, "uptimeText": "37 хв", "heatLevel": 1, "fps": 30},
                ]
            },
        },
        "videoPresets": {
            "props": {"label": "Авто · знижено через нагрів", "fpsNote": "", "fpsBrief": "", "busy": False}
        },
        "cameraAudio": {"props": {"state": "off", "text": "", "available": False}},
        "cameraZone": {"props": {"hasTarget": True}},
        "dvrRuntime": {
            "props": {"recording": False, "freeSpaceText": "вільно 672 ГБ", "lowSpace": False, "elapsedText": ""}
        },
        "broadcastRuntime": {
            "props": {
                "active": True,
                "streaming": True,
                "elapsedText": "18:04",
                "bitrateText": "2,5 Мбіт/с",
                "destinationSet": True,
                "protocol": "rtmp",
                "destinationMasked": "youtube.com/live2/…",
                "options": {"size": "720"},
            },
            "slots": {"stop": [[], None, None]},
        },
        "pcPower": {"props": {"level": "ok", "text": "не засне й не перезавантажиться під час польоту", "brief": ""}},
        "starlinkDish": {
            "props": {
                "details": {
                    "side": "drone",
                    "sideText": "Starlink",
                    "selfTest": "passed",
                    "power": {"nowW": 38, "maxW": 75},
                },
                "status": {"alerts": [], "alertsShort": [], "obstructedPct": 0.0},
                "ground": {},
            }
        },
        "setupScreen": {"props": {"active": False}},
        "flightAlerts": {"props": {"telemetrySeen": True}},
        "armBlock": {"props": {"reason": "", "checklist": []}},
        "controllerRuntime": {
            "props": {"health": "ready", "summary": "Пульт підключено через наш скрипт", "absent": False}
        },
        "fcLink": {"props": {"text": "дані надходять · MSP", "streaming": True}},
        "extraWindows": {"props": {"windows": [], "sources": []}},
        "hardwareAutoFix": {"props": {"note": "", "working": ""}},
        "flightTimeLeft": {
            "props": {"state": {"available": True, "seconds": 540, "text": "9:00", "level": "warn", "hint": ""}}
        },
        "hardwareTrends": {
            "props": {
                "history": {
                    "temp": stretch(temp),
                    "cell": [round(v, 3) for v in stretch(cell)],
                    "step": 5,
                    "span": 900,
                },
                "tempArrow": "↑",
                "cellArrow": "↓",
                "tempWarning": "",
                "cellWarning": "батарея сідає: за ~8 хв буде 3,3 В на банку",
                "warning": "",
            }
        },
    }


def hardware():
    return {"context": hardware_context(), "init": PANEL_INIT}


def hardware_expanded():
    s = hardware()
    s["init"] += "; cameraOpen: true; broadcastOpen: true; cameraSettingsWired: true"
    return s


SCENARIOS = {"hardware": hardware, "hardware-expanded": hardware_expanded}
