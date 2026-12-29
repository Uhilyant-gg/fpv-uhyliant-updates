"""A real flight through Starlink, second by second: what the link did to packets, for the virtual camera and for «Авто».

The profiles (profiles/starlink-*.json) come from flight logs of another system that flies through Starlink. Its drone
sends a small datagram 25 times a second, never repeated, with the drone's own clock in it; the log keeps when each one
arrived. That is a plain probe of the link from the drone to the pilot, the way our video goes, and it gives for every
second the very figures our station reports to «Авто»:

    lost      no datagram at all arrived in this second (an outage)
    loss100   share of the datagrams that never arrived, in 1/100 of a percent
    ping      the network delay the other system measured for its video in this second, ms
    jitter    RFC 3550 interarrival jitter of the datagrams at the end of the second, ms

What a profile does NOT know: how much the link could carry. The other system sent about 1 Mbit/s, so nothing here says
what 6 Mbit/s would have lost. And these are the link's figures: what the station makes of them on the way to «Авто»
(the gap of an outage counted as loss when the video returns, no ping for a while after it) is tools/auto_replay.py's. A profile holds no place, no name and nothing of the log but these four numbers.

In the camera's window: `профіль` (the list), `профіль starlink-a` (the video link lives that flight once, second by
second, then is as before), `профіль вимк`. It is played on top of the link (impair.Link.played): a cut, a scenario or
`відео втрати 5` set meanwhile keep working. The control link stays as it is: the way up was clean in those flights.

    python -m virtual_camera.starlink <flight log.json> <profile.json> [name]     make a profile from a log
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

PROFILES = Path(__file__).resolve().parent / "profiles"
PROBE = "net.tm2.event"
STATUS = "IF.TM"
PERIOD_MS = 40.3  # the probe's period by the drone's clock
MAIN_CAMERA = 100
NO_PING = 30  # before the other system's first figure: an idle Starlink


def from_log(records: dict) -> list[list[int]]:
    """[lost, loss100, ping, jitter] for every second of a flight log ({arrival µs: record})."""
    probes, pings = [], {}
    for key in sorted(records, key=int):
        record = records[key]
        if record.get("PT") == PROBE and "time" in record:
            probes.append((int(key) / 1000.0, float(record["time"])))
        elif record.get("PT") == STATUS:
            cams = (record.get("link") or {}).get("cams") or []
            net = next((c.get("net") or {} for c in cams if c.get("addr") == MAIN_CAMERA), {})
            if net.get("avg") is not None:
                pings[int(key) // 1_000_000] = int(net["avg"])
    if len(probes) < 2:
        raise ValueError("у цьому лозі немає пакетів " + PROBE)
    start = probes[0][0]
    seconds = int((probes[-1][0] - start) // 1000) + 1
    got = [0] * seconds  # datagrams that arrived in the second
    missed = [0] * seconds  # datagrams the drone sent before one that arrived in the second, never seen
    jitter_at = [None] * seconds
    jitter = 0.0
    for (arrived0, sent0), (arrived, sent) in zip(probes, probes[1:]):
        second = int((arrived - start) // 1000)
        got[second] += 1
        jitter += (abs((arrived - arrived0) - (sent - sent0)) - jitter) / 16.0
        jitter_at[second] = jitter
    # What never arrived: the holes in the drone's own clock, in the order it sent (the link also swaps datagrams). Its
    # clock ticks unevenly (40 ± 20 ms), so a hole is one only from 1.75 periods on.
    in_order = sorted(probes, key=lambda probe: probe[1])
    for (_, sent0), (arrived, sent) in zip(in_order, in_order[1:]):
        missed[int((arrived - start) // 1000)] += max(0, round((sent - sent0) / PERIOD_MS - 0.25) - 1)
    got[0] += 1
    rows, ping, held = [], NO_PING, 0.0
    first_second = int(start // 1000)
    for second in range(seconds):
        ping = pings.get(first_second + second, ping)
        if not got[second]:
            rows.append([1, 10000, ping, 0])
            continue
        # The datagrams of an outage are the outage, not loss of the second the link came back in: of that second only
        # the part that was empty counts.
        full = round(1000 / PERIOD_MS)
        after_outage = second and not got[second - 1]
        lost_here = min(missed[second], max(0, full - got[second])) if after_outage else missed[second]
        held = jitter_at[second] if jitter_at[second] is not None else held
        rows.append([0, round(10000 * lost_here / (lost_here + got[second])), ping, round(held)])
    return rows


def summary(rows: list[list[int]]) -> dict:
    outages, run = [], 0
    for lost, *_ in rows + [[0]]:
        if lost:
            run += 1
        elif run:
            outages.append(run)
            run = 0
    heard = [row for row in rows if not row[0]] or [[0, 0, 0, 0]]
    return {
        "seconds": len(rows),
        "outages": len(outages),
        "outageSeconds": sum(outages),
        "longestOutage": max(outages, default=0),
        "lossPercent": round(sum(row[1] for row in heard) / len(heard) / 100, 2),
        "pingMedian": sorted(row[2] for row in heard)[len(heard) // 2],
        "jitterMedian": sorted(row[3] for row in heard)[len(heard) // 2],
    }


def _files() -> dict:
    return {path.stem: path for path in PROFILES.glob("starlink-*.json")}


def names() -> list[str]:
    return sorted(_files())


def load(name: str) -> list[list[int]]:
    """The seconds of a profile by its name (see names())."""
    path = _files().get(name)  # one of the folder's own files, never a path made of the name
    if path is None:
        raise ValueError(f"немає такого профілю: {name} (є: {', '.join(names())})")
    rows = json.loads(path.read_text(encoding="utf-8"))["seconds"]
    if not rows or any(len(row) != 4 for row in rows):
        raise ValueError(f"профіль {name} зіпсований")
    return rows


def link_settings(row: list[int]) -> tuple[float, float, float]:
    """One second of a profile as impair.Link's loss %, delay ms and ± jitter ms.

    The delay is one way (half of the ping) and never less than the jitter, or Link would cut the early half of the
    spread off. Link's jitter is even over ±j, which RFC 3550 reads as about 2j/3."""
    lost, loss100, ping, jitter = row
    spread = jitter * 1.5
    return (100.0 if lost else loss100 / 100.0, max(ping / 2.0, spread), spread)


class Player:
    """Plays a profile on a link (impair.Link), one second of the flight a second, once."""

    def __init__(self, link, second_s: float = 1.0):
        self.link = link
        self.second_s = second_s
        self.name = ""
        self.at = 0
        self._run = 0  # every start and stop makes the older player thread leave
        self._lock = threading.Lock()

    def start(self, name: str) -> str:
        rows = load(name)
        with self._lock:
            self._run += 1
            run, self.name, self.at = self._run, name, 0
        threading.Thread(target=self._play, args=(run, rows), name="link-profile", daemon=True).start()
        about = summary(rows)
        return (
            f"Відео йде каналом «{name}»: {about['seconds']} с, обривів {about['outages']} "
            f"(разом {about['outageSeconds']} с, найдовший {about['longestOutage']} с)."
        )

    def stop(self) -> str:
        with self._lock:
            was, self.name = self.name, ""
            self._run += 1
            self.link.played = (0.0, 0.0, 0.0)
        return "Профіль каналу вимкнено." if was else "Профіль каналу не був увімкнений."

    def describe(self) -> dict:
        return {"name": self.name, "second": self.at}

    def _play(self, run: int, rows):
        began = time.monotonic()
        for at, row in enumerate(rows):
            with self._lock:
                if run != self._run:
                    return
                self.at = at
                self.link.played = link_settings(row)
            time.sleep(max(0.0, began + (at + 1) * self.second_s - time.monotonic()))
        with self._lock:
            if run == self._run:
                self.name = ""
                self.link.played = (0.0, 0.0, 0.0)


def command(player: Player, words: list[str]) -> str:
    """`профіль` (list) · `профіль <name>` · `профіль вимк`."""
    if not words:
        on = player.describe()
        now = f"Зараз: {on['name']}, секунда {on['second']}." if on["name"] else "Зараз: вимкнено."
        return now + "\n" + "\n".join(f"  {name}: {summary(load(name))}" for name in names())
    if words[0].lower() in ("вимк", "вимкнути", "off", "0", "ні"):
        return player.stop()
    try:
        return player.start(words[0].lower())
    except ValueError as error:
        return str(error)


def save(rows: list[list[int]], path: Path, name: str):
    lines = ",\n".join("  " + json.dumps(rows[i : i + 12])[1:-1] for i in range(0, len(rows), 12))
    head = {"name": name, "columns": ["lost", "loss100", "ping", "jitter"], "summary": summary(rows)}
    text = json.dumps(head, ensure_ascii=False, indent=1)[:-2] + ',\n "seconds": [\n' + lines + "\n ]\n}\n"
    path.write_text(text, encoding="utf-8")


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    target = Path(argv[1])
    rows = from_log(json.loads(Path(argv[0]).read_text(encoding="utf-8")))
    save(rows, target, argv[2] if len(argv) > 2 else target.stem)
    print(json.dumps(summary(rows), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
