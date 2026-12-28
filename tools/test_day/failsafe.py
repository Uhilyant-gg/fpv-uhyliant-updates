"""The IP-control safety check without props: what the flight controller itself sees while the station goes away.

    python tools/test_day/failsafe.py --host 192.168.1.220 --seconds 90

Watches, from the PC, three things on one clock (the PC's):
  * the station's process (FPV-Uhyliant.exe or ``python main.py``): when it disappears (killed = the link cut) and
    when it is back;
  * the flight controller over the camera's own FC port (Betaflight MSP, read-only questions only: MSP_STATUS_EX 150
    and MSP_RC 105, every 0.2 s): ARM, its arming-disable flags (RXLOSS = no receiver frames, FAILSAFE = failsafe on)
    and the channels it takes (the CRSF the camera's agent sends);
  * nothing else: nothing is written to the camera's files or settings, no speed is set (no ``stty``).

Safety of the port: the camera's FC port is opened only when another process already holds it open (the agent or
the FC scanner), so the camera's UART driver does no start-up (the known hang is in that start-up; CLAUDE.md «Тести
2.1.3»: «~1 open in 10 hangs under the stream»). Opened from a subshell (never the session leader): the port never
becomes the SSH session's controlling terminal. The question loop ends by itself after ``--seconds``.

While it runs the STATION LOSES the FC's data: this reader and the camera's agent read the same UART, each takes
bytes the other needed (the drone, 2.1.25: «Телеметрію втрачено» exactly inside every run, none outside). That is
this tool, not a fault: never judge the station's telemetry during a run.

Result: a JSON Lines file (one line per answer) and a summary: the station gone → RXLOSS / FAILSAFE after N s, the
station back → flags gone after N s, ARM ever on (must be never), the ARM channel's highest value.
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for path in (HERE.parent, ROOT / "src" / "app"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from test_day import camera  # noqa: E402

MSP_RC = 105
MSP_STATUS_EX = 150
# armingDisableFlags_e by bit (Betaflight's runtime_config.h of 4.2.11, 4.3.2, 4.4.3, 4.5.4 and master, 2026-12): bits 0–24 are
# the same in every list of 26 flags and more, two of them renamed on the way. Betaflight keeps the ARM switch last
# whatever the length. What a longer (newer or custom) list put between the two, this tool cannot know: it says so.
ARMING_FLAGS = (
    "NOGYRO",
    "FAILSAFE",
    "RXLOSS",
    "BAD_RX/NOT_DISARMED",
    "BOXFAILSAFE",
    "RUNAWAY",
    "CRASH",
    "THROTTLE",
    "ANGLE",
    "BOOTGRACE",
    "NOPREARM",
    "LOAD",
    "CALIB",
    "CLI",
    "CMS",
    "BST",
    "MSP",
    "PARALYZE",
    "GPS",
    "RESCUE_SW",
    "RPMFILTER/DSHOT_TELEM",
    "REBOOT_REQD",
    "DSHOT_BBANG",
    "ACC_CALIB",
    "MOTOR_PROTO",
)
ARM_SWITCH = "ARMSWITCH"
FULL_LIST = 26  # shorter lists (4.1 and older) have other names in the middle: only the first ones are common to all
COMMON_START = 6
ARM_CHANNEL = 4  # AUX1 = channel 5 (index 4): ARM on the owner's drone (fc_switches reads the real one; this is a log)


def remote_command(port: str, seconds: int, gap_us: int = 100000) -> str:
    """The camera's side: open the FC port (only if already held), print what it says, ask the two read-only
    questions every 2×gap, stop by itself after ``seconds``. Exit 4 = no such port, 5 = nobody holds it."""
    ask_status = "\\044M<\\000\\226\\226"  # $M< size 0, MSP_STATUS_EX (150 = 0x96), checksum 0x96
    ask_rc = "\\044M<\\000\\151\\151"  # $M< size 0, MSP_RC (105 = 0x69), checksum 0x69
    nap = f"usleep {gap_us} 2>/dev/null || sleep 0.1"
    return (
        f"P={port}; D={int(seconds)}; "
        '[ -c "$P" ] || { echo "no port $P" >&2; exit 4; }; '
        'H=$(ls -l /proc/[0-9]*/fd/ 2>/dev/null | grep -c "$P"); '
        '[ "$H" -gt 0 ] || { echo "nobody holds $P" >&2; exit 5; }; '
        "( exec 3<>\"$P\"; cat <&3 & C=$!; "
        "e=$(( $(cut -d. -f1 /proc/uptime) + D )); "
        'while [ "$(cut -d. -f1 /proc/uptime)" -lt "$e" ]; do '
        f"printf '{ask_status}' >&3; {nap}; printf '{ask_rc}' >&3; {nap}; done; "
        "kill $C 2>/dev/null )"
    )


def arming_flag(bit: int, count: int) -> str:
    """The name of an arming-disable bit in a controller's list of ``count`` flags; «невідомий прапорець N» when only
    that firmware's own source could tell."""
    if bit == count - 1:
        return ARM_SWITCH
    known = len(ARMING_FLAGS) if count >= FULL_LIST else COMMON_START
    return ARMING_FLAGS[bit] if bit < known else f"невідомий прапорець {bit}"


def parse_status_ex(payload: bytes) -> dict | None:
    """ARM and the arming-disable flags out of Betaflight's MSP_STATUS_EX."""
    if len(payload) < 16:
        return None
    flags = struct.unpack_from("<I", payload, 6)[0]
    extra = payload[15]
    at = 16 + extra
    if len(payload) < at + 5:
        return {"armed": bool(flags & 1), "disable": None, "names": None}  # INAV: the reply has no flags
    count = payload[at]
    disable = struct.unpack_from("<I", payload, at + 1)[0]
    names = [arming_flag(i, count) for i in range(min(count, 32)) if disable >> i & 1]
    return {"armed": bool(flags & 1), "disable": disable, "names": names}


def parse_rc(payload: bytes) -> list:
    return list(struct.unpack_from(f"<{len(payload) // 2}H", payload))


class StationWatch:
    """Is the station's process running? Sampled every 0.2 s on the PC's clock."""

    def __init__(self):
        import psutil

        self._psutil = psutil

    def running(self) -> bool:
        for proc in self._psutil.process_iter(["name", "cmdline"]):
            try:
                name = (proc.info["name"] or "").lower()
                if name == "fpv-uhyliant.exe":
                    return True
                if name.startswith("python") and any(str(a).endswith("main.py") for a in proc.info["cmdline"] or []):
                    return True
            except (self._psutil.Error, TypeError):
                continue
        return False


def summarize(rows: list) -> dict:
    """The timeline's numbers: the station's first gap and the controller's reaction to it."""
    out = {"answers": sum(1 for r in rows if r.get("kind") != "station"), "armed_ever": False, "arm_max": None}
    gone = back = None
    for row in rows:
        if row.get("kind") == "station":
            if not row["running"] and gone is None:
                gone = row["t"]
            elif row["running"] and gone is not None and back is None:
                back = row["t"]
        if row.get("armed"):
            out["armed_ever"] = True
        rc = row.get("rc")
        if rc and len(rc) > ARM_CHANNEL:
            out["arm_max"] = max(out["arm_max"] or 0, rc[ARM_CHANNEL])
    out["station_gone_t"], out["station_back_t"] = gone, back

    def first(after, until, flag, present=True):
        for row in rows:
            if row.get("names") is None or row["t"] < after or (until is not None and row["t"] > until):
                continue
            if (flag in row["names"]) == present:
                return round(row["t"] - after, 2)
        return None

    if gone is not None:
        out["rxloss_after_s"] = first(gone, back, "RXLOSS")
        out["failsafe_after_s"] = first(gone, back, "FAILSAFE")
    if back is not None:
        out["rxloss_gone_after_back_s"] = first(back, None, "RXLOSS", present=False)
    return out


def watch(host: str, seconds: int, port: str, out: Path, log=print) -> dict:
    from msp_runtime import MspParser

    record, known_hosts = {}, None
    try:
        folder = camera.station_data()
        record = camera.saved_camera(folder / "station.db", host)
        known_hosts = folder / "camera_known_hosts"
    except Exception as error:  # noqa: BLE001
        log(f"  (дані станції не прочитано: {type(error).__name__})")
    candidates = [c for c in camera.logins(record.get("id", "")) if c[0] == "key"]  # Uhiles: the station's key only
    session, kind, _p, state = camera.connect(host, candidates, known_hosts)
    if session is None:
        raise SystemExit(f"SSH: {state}")
    log(
        f"SSH: вхід ({kind}); слухаю {port} {seconds} с — поки слухаю, станція не бачить даних польотника (так і має бути)"
    )
    rows, lock, stop = [], threading.Lock(), threading.Event()
    t0 = time.time()

    def station_loop():
        try:
            station = StationWatch()
        except ImportError:
            log("  psutil немає: станцію не стежу")
            return
        last = None
        while not stop.is_set():
            running = station.running()
            if running != last:
                with lock:
                    rows.append({"t": round(time.time() - t0, 2), "kind": "station", "running": running})
                log(f"{time.time() - t0:7.2f} с  станція {'працює' if running else 'НЕ працює'}")
                last = running
            time.sleep(0.2)

    threading.Thread(target=station_loop, daemon=True).start()
    parser, last_shown = MspParser(), None
    _stdin, stdout, stderr = session.client.exec_command(remote_command(port, seconds), timeout=seconds + 15)
    channel = stdout.channel
    channel.settimeout(1.0)
    try:
        while True:
            try:
                data = channel.recv(4096)
            except TimeoutError:
                if channel.exit_status_ready():
                    break
                continue
            if not data:
                break
            now = round(time.time() - t0, 2)
            for frame in parser.feed(data):
                row = None
                if frame.command == MSP_STATUS_EX:
                    status = parse_status_ex(frame.payload)
                    if status:
                        row = {"t": now, "kind": "status", **status}
                elif frame.command == MSP_RC:
                    row = {"t": now, "kind": "rc", "rc": parse_rc(frame.payload)}
                if row is None:
                    continue
                with lock:
                    rows.append(row)
                names = row.get("names")
                said = "прапорці невідомі" if names is None else (", ".join(names) or "прапорців немає")
                shown = (row.get("armed"), said) if row["kind"] == "status" else None
                if shown is not None and shown != last_shown:
                    log(f"{now:7.2f} с  ARM {'ТАК' if shown[0] else 'ні'} · {shown[1]}")
                    last_shown = shown
    finally:
        stop.set()
        code = channel.recv_exit_status() if channel.exit_status_ready() else None
        err = stderr.read().decode("utf-8", "replace").strip() if code else ""
        session.close()
    if code in (4, 5):
        raise SystemExit(f"камера: {err} (порт не відкрито)")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row) + "\n")
    result = summarize(rows)
    result["file"] = str(out)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", required=True)
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--port", default="/dev/ttyS3", help="the camera's FC (MSP) port")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    out = args.out or Path.home() / "AppData/Local/FPV-Uhyliant/test-day" / time.strftime(
        "failsafe-%Y%m%d-%H%M%S.jsonl"
    )
    result = watch(args.host, args.seconds, args.port, out)
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
