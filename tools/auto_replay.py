"""«Авто» of the camera on a recorded Starlink flight: what it would have done, second by second.

    python tools/auto_replay.py                       both flights, «Авто 1» (0,1…6 Мбіт/с) and «Авто 2» (0,1…1,2)
    python tools/auto_replay.py starlink-a --seconds  every second of one flight

The camera agent's own «Авто» (src/agent/auto_replay.c includes uhagent.c whole) gets, for every second of a profile
(tools/virtual_camera/starlink.py), the figures the station would have reported. Windows builds and runs it in this PC's
Linux, as tools/check_touched.py does. What it cannot show: a recorded second is as bad at any bitrate, so the answer of
the link to a lower bitrate is not here, and a profile knows only the way from the drone; only what «Авто» makes of the outages, losses and delays of a real flight.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from virtual_camera import starlink  # noqa: E402

SOURCE = ROOT / "src" / "agent" / "auto_replay.c"
DISTRO = os.environ.get("UH_WSL", "Ubuntu-26.04")
REASONS = (
    "—",
    "старт",
    "вниз",
    "найнижче",
    "вгору",
    "найвище",
    "межі",
    "не чути станції",
    "немає відео",
    "немає цифр",
    "друга камера вниз",
    "друга камера вгору",
    "пауза",
    "чекає",
)
WHY = {1: "затримка", 2: "втрати", 4: "нерівно"}
# name, lowest, highest kbit/s: the two «Авто» of the presets as they are after an installation
LIMITS = (("Авто 1", 100, 6144), ("Авто 2", 100, 1216))


def _linux(path: Path) -> str:
    drive, rest = path.resolve().as_posix().split(":", 1)
    return f"/mnt/{drive.lower()}{rest}"


def build(folder: Path) -> list[str]:
    """The command that runs the replay; built into `folder` (on Windows: in Linux, under /tmp)."""
    flags = "-O1 -pthread -w"
    if os.name != "nt":
        cc = shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")
        if not cc:
            raise RuntimeError("немає компілятора C")
        out = folder / "auto_replay"
        subprocess.run([cc, *flags.split(), "-o", str(out), str(SOURCE)], check=True)
        return [str(out)]
    out = f"/tmp/uh-auto-replay-{os.getpid()}"
    wsl = ["wsl.exe", "-d", DISTRO, "-e"]
    done = subprocess.run([*wsl, "gcc", *flags.split(), "-o", out, _linux(SOURCE)], capture_output=True)
    if done.returncode:
        raise RuntimeError("Linux цього ПК не зібрав агента: " + done.stderr.decode("utf-8", "replace")[-400:])
    return [*wsl, out]


def replay(run: list[str], rows, low, high, ping_limit=150, react=1, gap_as_loss=False, both_ways=False) -> list[dict]:
    """One dict a second: kbps, fps, reason, why, pause. gap_as_loss: the second the video returns in carries the
    outage's packets as loss, as a station up to 2.1.54-rc10 counted them (rtp_relay.Outages tells them apart now). both_ways: the way up dies with the video, so the camera
    stops hearing the station (auto_replay.c says why each of the two has both ways)."""
    text = "".join(f"{a} {b} {c} {d}\n" for a, b, c, d in rows)
    args = [low, high, ping_limit, react, int(gap_as_loss), int(both_ways)]
    done = subprocess.run([*run, *map(str, args)], input=text.encode(), capture_output=True, check=True)
    keys = ("kbps", "fps", "reason", "why", "pause")
    seconds = [dict(zip(keys, map(int, line.split()))) for line in done.stdout.decode().splitlines()]
    if len(seconds) != len(rows):
        raise RuntimeError(f"«Авто» відповіло на {len(seconds)} секунд із {len(rows)}")
    return seconds


def judge(rows, seconds, low: int, high: int) -> dict:
    """What a flight looked like: where the bitrate was, and how much of the time low for nothing."""
    n = len(rows)
    heard = [(row, s) for row, s in zip(rows, seconds) if not row[0]]
    calm = [
        (row, s) for row, s in heard if row[1] < 50 and row[2] <= 120 and row[3] < 30
    ]  # a second nothing was wrong in
    down = sum(1 for a, b in zip(seconds, seconds[1:]) if b["kbps"] < a["kbps"])
    # After each outage that began above the lowest: seconds from its end until the bitrate of just before THAT outage
    # is back (later outages on the way count as waiting too); None = it never came back in this flight. An outage
    # that began at an already lowered bitrate is measured against the lowered one: read it together with "top".
    backs, i = [], 1
    while i < n:
        if not (rows[i][0] and not rows[i - 1][0]):
            i += 1
            continue
        before = seconds[i - 1]["kbps"]
        end = i
        while end < n and rows[end][0]:
            end += 1
        if before > low and end < n:
            back = next((k for k in range(end, n) if not rows[k][0] and seconds[k]["kbps"] >= before), None)
            backs.append(None if back is None else back - end)
        i = end
    came = sorted(b for b in backs if b is not None)
    return {
        "seconds": n,
        "mean": round(sum(s["kbps"] for _, s in heard) / max(1, len(heard))),
        "lowest": round(100 * sum(s["kbps"] <= low for _, s in heard) / max(1, len(heard))),
        "under_quarter": round(100 * sum(s["kbps"] < high / 4 for _, s in heard) / max(1, len(heard))),
        "top": round(100 * sum(s["kbps"] >= high * 0.9 for _, s in heard) / max(1, len(heard))),
        "calm": len(calm),
        "calm_low": round(100 * sum(s["kbps"] < high / 4 for _, s in calm) / max(1, len(calm))),
        "under_30fps": round(100 * sum(s["fps"] < 30 for _, s in heard) / max(1, len(heard))),
        "steps_down": down,
        "pauses": sum(s["pause"] for s in seconds),
        "back_counted": len(backs),
        "back_never": len(backs) - len(came),
        "back_median": came[len(came) // 2] if came else None,
        "back_worst": max(came, default=None),
    }


def said(j: dict) -> str:
    back = "жодного обриву вище дна" if not j["back_counted"] else "не повернулось жодного разу"
    if j["back_median"] is not None:
        back = f"до бітрейту перед обривом за {j['back_median']} с (найдовше {j['back_worst']} с)"
        back += f", не повернулось {j['back_never']} з {j['back_counted']}" if j["back_never"] else ""
    return (
        f"у середньому {j['mean']} кбіт/с; біля верхньої межі {j['top']} % часу, нижче чверті {j['under_quarter']} %, "
        f"на дні {j['lowest']} %; у спокійні секунди ({j['calm']}) нижче чверті {j['calm_low']} %; "
        f"менше 30 к/с {j['under_30fps']} %; кроків униз {j['steps_down']}, пауз відео {j['pauses']}; "
        f"після обриву: {back}"
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("profiles", nargs="*", help=", ".join(starlink.names()))
    parser.add_argument("--seconds", action="store_true", help="кожна секунда: цифри каналу й що зробило «Авто»")
    parser.add_argument("--react", type=int, default=1, help="реакція «Авто»: 0 спокійна, 1 середня, 2 швидка")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as folder:
        run = build(Path(folder))
        for name in args.profiles or starlink.names():
            rows = starlink.load(name)
            print(f"\n{name}: {starlink.summary(rows)}")
            alone = [[lost, 10000 if lost else 0, 30, 0] for lost, *_ in rows]
            for label, low, high in LIMITS:
                seconds = replay(run, rows, low, high, react=args.react)
                print(f"  {label} ({low}…{high}): {said(judge(rows, seconds, low, high))}")
                for both, way in ((False, "станцію чути"), (True, "станцію теж не чути")):
                    for gap, word in ((False, "повернення чисте"), (True, "стара станція: пакети обриву як втрати")):
                        only = replay(run, alone, low, high, react=args.react, gap_as_loss=gap, both_ways=both)
                        print(f"    лише обриви, {way}, {word}: {said(judge(alone, only, low, high))}")
                if args.seconds:
                    for i, (row, s) in enumerate(zip(rows, seconds)):
                        why = "+".join(word for bit, word in WHY.items() if s["why"] & bit)
                        link = "ОБРИВ" if row[0] else f"втрати {row[1] / 100:5.1f} %  {row[2]:3d} мс  ±{row[3]:2d}"
                        print(
                            f"    {i:4d}  {link:28}  {s['kbps']:5d} кбіт/с {s['fps']:2d} к/с  {REASONS[s['reason']]} {why}"
                        )
        if os.name == "nt":
            subprocess.run([*run[:-1], "rm", "-f", run[-1]], capture_output=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
