"""The «Пульт» mockup's sample data (1-windows-compact.html, third window) as fake runtimes for tools/window_shots.py."""

from __future__ import annotations

from window_shot_scenarios import gap, stretch, wave  # noqa: F401


def controller():
    age = [round(v, 1) for v in stretch(wave(30, 18, 3, 5))]
    channels = [1500, 1500, 1000, 1500, 1000, 1500, 1000, 1000, 1500, 1500, 1500, 1500, 1500, 1500, 1500, 1000]
    channels[0], channels[1], channels[2], channels[3] = 1530, 1470, 1000, 1500
    actions = [
        {
            "key": "swap",
            "name": "Поміняти потоки місцями",
            "kind": "switch",
            "hint": "",
            "text": "не призначено",
            "assigned": False,
            "channel": -1,
            "learning": False,
            "fc": "",
        },
        {
            "key": "pip",
            "name": "Картинка в картинці",
            "kind": "switch",
            "hint": "",
            "text": "не призначено",
            "assigned": False,
            "channel": -1,
            "learning": False,
            "fc": "",
        },
        {
            "key": "ircut",
            "name": "Шторка: день / ніч",
            "kind": "switch",
            "hint": "",
            "text": "не призначено",
            "assigned": False,
            "channel": -1,
            "learning": False,
            "fc": "",
        },
        {
            "key": "preset",
            "name": "Пресет відео «Кам 1»",
            "kind": "switch",
            "hint": "",
            "text": "не призначено",
            "assigned": False,
            "channel": -1,
            "learning": False,
            "fc": "",
        },
        {
            "key": "rec",
            "name": "Запис",
            "kind": "switch",
            "hint": "",
            "text": "не призначено",
            "assigned": False,
            "channel": -1,
            "learning": False,
            "fc": "",
        },
        {
            "key": "zoom",
            "name": "Зум",
            "kind": "axis",
            "hint": "",
            "text": "канал 16",
            "assigned": True,
            "channel": 15,
            "learning": False,
            "fc": "",
        },
        {
            "key": "zone",
            "name": "Зона",
            "kind": "switch",
            "hint": "",
            "text": "канал 10",
            "assigned": True,
            "channel": 9,
            "learning": False,
            "fc": "",
        },
        {
            "key": "target",
            "name": "Захват цілі",
            "kind": "switch",
            "hint": "",
            "text": "канал 9",
            "assigned": True,
            "channel": 8,
            "learning": False,
            "fc": "",
        },
        {
            "key": "zoneZoom",
            "name": "Зум зони",
            "kind": "axis",
            "hint": "",
            "text": "не призначено",
            "assigned": False,
            "channel": -1,
            "learning": False,
            "fc": "",
        },
    ]
    return {
        "context": {
            "controllerRuntime": {
                "props": {
                    "controllerName": "TX16S",
                    "summary": "",
                    "wizardActive": False,
                    "wizardPrompt": "",
                    "wizardStep": "",
                    "stepError": "",
                    "channels": [],
                    "canConfigure": False,
                    "canForget": False,
                    "restored": False,
                }
            },
            "controllerActions": {
                "props": {
                    "channels": channels,
                    "via": "script",
                    "channelRoles": ["крен", "тангаж", "газ", "рискання"] + [""] * 12,
                    "channelFc": [""] * 16,
                    "sticks": {"крен": 0, "тангаж": 1, "газ": 2, "рискання": 3},
                    "sticksKnown": True,
                    "live": {"target": "посередині · захват", "zone": "вимкнена", "zoom": "1,0×"},
                    "livePos": {"target": 1, "zone": 0},
                    "actions": actions,
                    "conflicts": [],
                    "offer": {},
                    "learning": False,
                    "message": "",
                    "swapText": "не призначено",
                    "updateHz": 250,
                    "fcKnown": True,
                    "fcSwitches": [
                        {"channel": 4, "name": "ANGLE", "kind": "mode", "block": True},
                        {"channel": 5, "name": "ARM", "kind": "arm", "block": True},
                    ],
                    "armState": "disarmed",
                    "failsafeCount": 0,
                    "ageHistory": {"values": age, "lost": [False] * 180, "step": 5, "span": 900},
                },
                "slots": {
                    "statusLine": [["var"], "map", {"text": "ok", "level": "ok", "problem": ""}],
                    "noteLink": [["var"], None, None],
                    "setWatching": [["bool"], None, None],
                },
            },
            "cameraAgent": {
                "props": {
                    "link": {
                        "on": True,
                        "answering": True,
                        "state": "active",
                        "ageMs": 18,
                        "lossPct": 0.0,
                        "rttMs": 18,
                    },
                    "state": {"text": "працює", "level": "ok"},
                    "failsafe": "stop",
                    "holdSeconds": 3.0,
                    "holdMin": 1.0,
                    "holdMax": 10.0,
                    "holdDefault": 3.0,
                    "message": "",
                    "enabled": True,
                },
                "slots": {"setFailsafe": [["str"], None, None], "setHoldSeconds": [["str"], None, None]},
            },
        },
        "init": "",
    }


SCENARIOS = {"controller": controller}
