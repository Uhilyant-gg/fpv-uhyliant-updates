"""Drives the windows of the TRIAL station running on this computer (tools/trial_station: what it may and may not do).

    python tools/trial_ctl.py state                     the page, the open windows, whether motors may run
    python tools/trial_ctl.py items [--all]             texts and buttons on the screen (+ = may be pressed)
    python tools/trial_ctl.py picture window.png        a picture of the window, also when it is behind others
    python tools/trial_ctl.py open station:osd          opens a window (a wrong name prints the list)
    python tools/trial_ctl.py press homeThemeToggle     presses a button by its name (several: add 1, 2, …)
    python tools/trial_ctl.py wheel hardwareScroll 3    the wheel, down with a plus, up with a minus
    python tools/trial_ctl.py escape                    the Escape key
    python tools/trial_ctl.py close devices             closes a window that has no named close button

The video preset of camera 1, in an open flight (the answer's «before» is the one to put back;
a person's own bitrate or no preset at all cannot be put back: the first press is refused then):

    python tools/trial_ctl.py press flightBarStream1        opens the list
    python tools/trial_ctl.py press flightBarPresetAuto     «Авто 1»; flightBarPresetAuto2, flightBarPreset6, flightBarPreset9
    python tools/trial_ctl.py escape                        when «windows» still names flightBarPresetMenu (after 6 and 9)

Exit code 0 = done, 1 = the station refused (the reason is printed), 2 = no trial station answers.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import socket
import sys
import time
from pathlib import Path

NO_STATION = 2
SETTLE_S = 0.4  # a window opens, a list glides


class NoStation(Exception):
    pass


def mark_file() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    base = base if base.name == "FPV-Uhyliant-Trial" else base / "FPV-Uhyliant-Trial"  # as trial_main.own_folder()
    return base / "FPV-Uhyliant" / "test-mode.json"


def ask(do, file=None, timeout=25, **arguments) -> dict:
    try:
        mark = json.loads((file or mark_file()).read_text(encoding="utf-8"))
        port, secret = int(mark["port"]), str(mark["secret"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise NoStation("пробна станція з тестовим режимом не працює") from error
    line = json.dumps({"secret": secret, "do": do, **arguments}).encode("utf-8") + b"\n"
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
            s.sendall(line)
            got = b"".join(iter(lambda: s.recv(1 << 16), b""))
        return json.loads(got)
    except (OSError, ValueError) as error:
        raise NoStation("станція не відповіла") from error


def item_lines(items, everything=False) -> list[str]:
    lines = []
    for item in items:
        if not item.get("seen") and not everything:
            continue
        button = "allowed" in item
        mark = "+" if item.get("allowed") else ("-" if button else " ")
        more = "" if item.get("enabled", True) else " (неактивна)"
        more += " [увімкнено]" if item.get("checked") else ""
        text = item["text"] or item.get("label", "")
        lines.append(f"{mark} {item['name'] or '·':32} {' '.join(text.split())}{more}")
    return lines


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("do", choices=("state", "items", "picture", "open", "press", "wheel", "escape", "close"))
    parser.add_argument("name", nargs="?")
    parser.add_argument("number", nargs="?", type=int)
    parser.add_argument("--all", action="store_true", help="items: also what is scrolled out of sight")
    parser.add_argument("--json", action="store_true", help="the station's answer as it is")
    x = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    arguments = {}
    if x.do in ("open", "press", "wheel", "close"):
        if not x.name:
            parser.error("потрібне ім’я")
        arguments["name"] = x.name
    if x.do == "picture" and not x.name:
        parser.error("потрібен файл для картинки")
    if x.do == "wheel":
        arguments["notches"] = 1 if x.number is None else x.number
    if x.do == "press" and x.number is not None:
        arguments["number"] = x.number
    try:
        answer = ask(x.do, **arguments)
        if answer.get("ok") and x.do == "wheel":
            time.sleep(SETTLE_S)
            answer |= ask("scrolled", name=x.name)
        elif answer.get("ok") and x.do in ("open", "press", "escape", "close"):
            time.sleep(SETTLE_S)
            answer |= {"state": ask("state")}
    except NoStation as error:
        print(error, file=sys.stderr)
        return NO_STATION
    if not answer.get("ok"):
        print("відмова:", answer.get("why", "?"), file=sys.stderr)
        return 1
    if x.do == "picture":
        Path(x.name).write_bytes(base64.b64decode(answer["png"]))
        print(x.name)
    elif x.do == "items" and not x.json:
        print("\n".join(item_lines(answer["items"], x.all)))
    else:
        print(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
