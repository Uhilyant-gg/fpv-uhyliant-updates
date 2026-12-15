"""The mockups' sample data (docs/design/windows-concept, 2026-12-15) as fake station runtimes for tools/window_shots.py.

Each scenario: {"context": {name: {"props": {...}, "slots": {slot: [[arg types], result type, value]}}}, "init": QML}.
Arg types: str/int/bool/var; result types: str/int/bool/map/list or None.
"""

from __future__ import annotations

import math
import time


def wave(n, base, amp, shift):
    return [base + amp * math.sin(i * 0.7 + shift) + amp * 0.6 * math.sin(i * 1.9 + shift * 2) for i in range(n)]


def stretch(points, n=180):
    """The mockup's 30 points over the station's 180 (15 minutes in 5-second points)."""
    return [round(points[min(len(points) - 1, i * len(points) // n)], 2) for i in range(n)]


def gap(n=180, first=18, last=20, of=30):
    return [first * n // of <= i < last * n // of for i in range(n)]


def connection_context(started_ms: float):
    delay = wave(30, 42, 4, 1)
    delay[11], delay[12] = 120, 95
    loss = [max(0.0, v) for v in wave(30, 0.3, 0.3, 2)]
    loss[11] = 4
    lost = gap()
    delay_h = [None if lost[i] else v for i, v in enumerate(stretch(delay))]
    loss_h = [None if lost[i] else v for i, v in enumerate(stretch(loss))]
    dns = [
        {"name": "Cloudflare", "host": "1.1.1.1", "ms": 46, "answered": 3, "tries": 3},
        {"name": "Google", "host": "8.8.8.8", "ms": 61, "answered": 3, "tries": 3},
    ]
    statuses = {
        "c1": {
            "cloud": {"state": "available", "latencyMs": 42, "label": "42 мс"},
            "local": {"state": "available", "latencyMs": 3, "label": "3 мс"},
            "static": {"state": "unavailable", "latencyMs": None, "label": "недоступно"},
            "starlink": {"state": "unavailable", "latencyMs": None, "label": "недоступно"},
        }
    }
    kinds = {
        "cloud": {"available": True, "reason": ""},
        "local": {"available": True, "reason": ""},
        "static": {"available": False, "reason": "ПК не має білої адреси в інтернеті"},
        "starlink": {"available": False, "reason": "IPv6 немає: прямий шлях до камери закритий"},
    }
    return {
        "devicesModel": {"props": {"activeId": "c1", "activeName": "CDA2F2"}},
        "connectionsRuntime": {
            "props": {
                "selected": {"c1": "cloud"},
                "statuses": statuses,
                "types": [],
                "ipv6": {},
                "addressNotes": {},
                "cameraFacts": {},
                "pathEvents": [{"time": "12:05", "text": "Авто: LAN → WireGuard без зупинки"}],
            },
            "slots": {
                "labelFor": [["str", "str"], "str", "Через WireGuard"],
                "wireguardFor": [["str"], "bool", True],
                "checkIpv6": [["str"], None, None],
                "autoFor": [["str"], "bool", True],
                "availableKinds": [["str"], "map", kinds],
                "setAuto": [["str", "bool"], None, None],
                "select": [["str", "str"], "bool", True],
            },
        },
        "linkDoctor": {
            "props": {
                "details": {
                    "internet": True,
                    "hasStream": True,
                    "lossPct": 0.0,
                    "jitterMs": 3,
                    "kbps": 4300,
                    "codec": "H.265",
                    "hiddenFrames": 3,
                },
                "code": "ok",
                "text": "",
                "level": "ok",
                "advice": [],
                "delaySplit": {"channel": 28, "pc": 14, "total": 42, "measured": False, "words": ""},
            }
        },
        "linkMonitor": {
            "props": {
                "lost": False,
                "lostSeconds": 0,
                "fps": 30,
                "frameSize": "1280×720",
                "held": False,
                "framesReceived": 21640,
            }
        },
        "starlinkDish": {"props": {"available": False, "status": {}, "reason": "", "lastOutageCause": ""}},
        "dnsPing": {"props": {"results": dns, "running": False}},
        "pcNetwork": {
            "props": {
                "state": {"state": "ready", "text": "Wi-Fi 192.168.1.152 · 1201 Мбіт/с", "detail": "uhhub 10.47.0.1"}
            }
        },
        "videoFec": {"props": {"status": {"state": "ok", "text": "Авто · запас не потрібен · відновлено 41 пак."}}},
        "fcLink": {"props": {"streaming": True, "text": "дані надходять · MSP"}},
        "flightAlerts": {"props": {"telemetrySeen": True}},
        "setupScreen": {"props": {"active": False}},
        "cameraFollow": {"props": {"notes": {}}},
        "videoFirewall": {"props": {"state": "ok", "needed": False}},
        "wireguardHub": {
            "props": {"state": "ready", "reach": {"ok": True, "message": "хаб працює"}, "message": "працює"},
            "slots": {"meetReason": [["str"], "str", ""], "relayFor": [["str"], "map", {}]},
        },
        "groupServer": {"props": {"wireguardText": "WireGuard · 10.47.0.1", "serverPingMs": 26}},
        "linkWatch": {
            "props": {
                "history": {"delay": delay_h, "loss": loss_h, "lost": lost, "step": 5, "span": 900},
                "worsening": False,
                "trendText": "",
                "graph": {},
                "longGraph": {},
            }
        },
        "linkAutoFix": {"props": {"fixes": [], "notice": ""}},
        "preflightCheck": {
            "props": {"problems": [], "running": False},
            "slots": {"problemsFor": [["str"], "list", []]},
        },
        "blackBox": {"props": {"startedMs": started_ms, "active": True}},
    }


def connection():
    started = time.time() * 1000 - (12 * 60 + 40) * 1000
    return {
        "context": connection_context(started),
        "init": "linkLabel: 'WireGuard'; outageList: [{time: '12:31:02', seconds: 46, cause: 'відео не надходило', side: ''}]",
    }


def connection_expanded():
    s = connection()
    s["context"]["linkWatch"]["props"]["history"]["delay"] = s["context"]["linkWatch"]["props"]["history"]["delay"]
    s["init"] += "; openKey: 'channel'; diagOpen: true"
    return s


SCENARIOS = {
    "connection": connection,
    "connection-expanded": connection_expanded,
}
