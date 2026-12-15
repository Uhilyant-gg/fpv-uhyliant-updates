"""«Дрон далеко» і Starlink «обхід» (owner 2026-12-11, Starlink proposals 3 and the BYPASS question): where the PC and the
camera are on the internet, whether the WireGuard tunnel between them comes up DIRECTLY (no relay exists yet) and how
fast it comes back after each gap, whether the camera's IPv6 is open from outside (Starlink's router firewall).

    python tools/test_day/reach_watch.py --label hotspot --minutes 10
    python tools/test_day/reach_watch.py --label bypass --minutes 15

Read-only. Nothing is written to the camera or the station; the camera is pinged through the tunnel (1×/s), its IPv6 SSH
port gets a TCP connect (no login) every 15 s, the rendezvous is only read. Ctrl+C ends it early; the summary is
written either way to %LOCALAPPDATA%\\FPV-Uhyliant\\test-day\\<date>\\<time>-<label>\\ (reach.csv, summary.md), together
with the video outages the station's own flight recorder saw in that time (if a flight was on).
"""

from __future__ import annotations

import argparse
import csv
import gzip
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src" / "app"))

import meet  # noqa: E402

DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FPV-Uhyliant"
INSTALLED_URL = (
    Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Programs/FPV Uhyliant/app/current/_internal/agent/meet.url"
)
BLACK_BOX = Path.home() / "Documents" / "FPV Uhyliant" / "Чорна скринька"
CGNAT = ipaddress.ip_network("100.64.0.0/10")


def kind_of(address: str) -> str:
    """public / CGNAT (Starlink, SIM) / private (a router's LAN) / "" none."""
    try:
        ip = ipaddress.ip_address(address.strip("[]"))
    except ValueError:
        return ""
    if ip.version == 4 and ip in CGNAT:
        return "CGNAT"
    return "private" if ip.is_private else "public"


def local_address(family) -> str:
    """This PC's own address the internet route goes out with (nothing is sent)."""
    target = ("2001:4860:4860::8888", 53) if family == socket.AF_INET6 else ("8.8.8.8", 53)
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as s:
            s.connect(target)
            return s.getsockname()[0]
    except OSError:
        return ""


def ping(host: str) -> float | None:
    """ms through the tunnel, None when it did not answer within 0.9 s."""
    flag = "-n" if os.name == "nt" else "-c"
    wait = ["-w", "900"] if os.name == "nt" else ["-W", "1"]
    done = subprocess.run(
        ["ping", flag, "1", *wait, host],
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if done.returncode != 0 or "TTL=" not in done.stdout.upper():
        return None
    found = re.search(r"[=<]\s*(\d+(?:[.,]\d+)?)\s*(?:ms|мс)", done.stdout)
    return float(found.group(1).replace(",", ".")) if found else 0.0


def tcp_state(host: str, port: int = 22, timeout: float = 3.0) -> str:
    """open / refused (reachable, nothing listens) / closed (no answer: a firewall) / "" no address."""
    if not host:
        return ""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return "open"
    except ConnectionRefusedError:
        return "refused"
    except OSError:
        return "closed"


def camera_peer(camera_id: str = ""):
    """(id, tunnel address, public key) of the station's camera from its WireGuard book."""
    books = sorted(DATA.glob("accounts/*/wireguard-peers.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for book in books:
        peers = (json.loads(book.read_text(encoding="utf-8")) or {}).get("peers") or {}
        for cid, peer in peers.items():
            if cid.startswith("station-") or (camera_id and cid != camera_id):
                continue
            return cid, peer.get("ip", ""), peer.get("key", "")
    return "", "", ""


def meet_client():
    url = meet.base_url(path=INSTALLED_URL if INSTALLED_URL.exists() else meet.URL_FILE)
    return meet.Client(url) if url else None


def recorder_outages(since_wall: float) -> list[dict]:
    """Video outages (lost) the station's flight recorder saw after ``since_wall`` (newest flights only)."""
    out = []
    if not BLACK_BOX.exists():
        return out
    for folder in sorted(BLACK_BOX.iterdir(), reverse=True)[:5]:
        path = folder / "recorder.jsonl.gz"
        if not path.exists() or path.stat().st_mtime < since_wall:
            continue
        start, lost_at, link = None, None, ""
        try:
            for line in gzip.open(path, "rt", encoding="utf-8"):
                d = json.loads(line)
                start = d.get("startedWall", start)
                link = d.get("link", link)
                if "lost" not in d or "t" not in d or start is None:
                    continue
                wall = start + d["t"]
                if d["lost"] and lost_at is None:
                    lost_at = wall
                elif not d["lost"] and lost_at is not None:
                    if lost_at >= since_wall:
                        out.append({"at": lost_at, "seconds": round(wall - lost_at, 1), "link": link})
                    lost_at = None
        except (OSError, EOFError, ValueError):
            continue
    return sorted(out, key=lambda o: o["at"])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Зв’язок ПК ↔ камера через інтернет: прямий шлях, IPv6, повернення")
    parser.add_argument("--label", default="reach")
    parser.add_argument("--minutes", type=float, default=10)
    parser.add_argument("--camera", default="", help="id камери (за замовчуванням перша в книзі WireGuard)")
    args = parser.parse_args(argv)

    camera_id, tunnel, camera_key = camera_peer(args.camera)
    if not tunnel:
        print("✗ камеру в книзі WireGuard станції не знайдено")
        return 2
    client = meet_client()
    folder = DATA / "test-day" / datetime.now().strftime("%Y-%m-%d") / f"{datetime.now():%H%M%S}-{args.label}"
    folder.mkdir(parents=True, exist_ok=True)
    print(f"Камера {camera_id[:6]} у тунелі {tunnel}; файли: {folder}")
    started_wall, end = time.time(), time.monotonic() + args.minutes * 60
    rows, facts = [], {"pc": {}, "camera": {}, "ipv6In": {}}
    up, gaps, gap_from = None, [], None
    next_slow = next_v6 = 0.0
    camera_v6 = ""
    try:
        while time.monotonic() < end:
            now = time.monotonic()
            ms = ping(tunnel)
            row = {"wall": round(time.time(), 1), "tunnelMs": "" if ms is None else ms}
            if ms is not None and up is False and gap_from is not None:
                gaps.append({"at": gap_from[1], "seconds": round(now - gap_from[0], 1)})
                print(f"  тунель повернувся за {gaps[-1]['seconds']} с")
            if ms is None and up is not False:
                gap_from = (now, time.time())
                print(f"  {datetime.now():%H:%M:%S} тунель мовчить")
            up = ms is not None
            if now >= next_slow:
                next_slow = now + 10
                pc4, pc6 = local_address(socket.AF_INET), local_address(socket.AF_INET6)
                public = client.my_ip() if client else ""
                facts["pc"] = {"lan": pc4, "lanKind": kind_of(pc4), "public": public, "v6": pc6, "v6Kind": kind_of(pc6)}
                if client and camera_key:
                    status, answer = client.get(meet.id_for(camera_key))
                    rec = (answer or {}).get("rec") or {}
                    v6 = [a for a in rec.get("v6") or [] if kind_of(a) == "public"]
                    camera_v6 = v6[0] if v6 else ""
                    facts["camera"] = {
                        "record": status,
                        "public": (answer or {}).get("ip", ""),
                        "publicKind": kind_of((answer or {}).get("ip", "")),
                        "lan": rec.get("lan") or [],
                        "v6": camera_v6,
                    }
                row.update(pcLan=pc4, pcPublic=public, pcV6=pc6, cameraPublic=facts["camera"].get("public", ""))
            if camera_v6 and pc6 and now >= next_v6:
                next_v6 = now + 15
                state = tcp_state(camera_v6)
                facts["ipv6In"][state] = facts["ipv6In"].get(state, 0) + 1
                row["cameraV6Ssh"] = state
            rows.append(row)
            time.sleep(max(0.0, 1.0 - (time.monotonic() - now)))
    except KeyboardInterrupt:
        pass
    if up is False and gap_from is not None:
        gaps.append({"at": gap_from[1], "seconds": None})
    with open(folder / "reach.csv", "w", newline="", encoding="utf-8") as f:
        keys = sorted({k for r in rows for k in r})
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)
    answered = [r["tunnelMs"] for r in rows if r.get("tunnelMs") != ""]
    outages = recorder_outages(started_wall)
    summary = {
        "label": args.label,
        "seconds": len(rows),
        "tunnelUpPct": round(100 * len(answered) / len(rows), 1) if rows else 0,
        "tunnelMedianMs": sorted(answered)[len(answered) // 2] if answered else None,
        "tunnelGaps": gaps,
        "videoOutages": outages,
        **facts,
    }
    (folder / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [
        f"# {args.label}: {datetime.fromtimestamp(started_wall):%H:%M:%S}, {len(rows)} с",
        f"- ПК: LAN {facts['pc'].get('lan')} ({facts['pc'].get('lanKind')}), назовні IPv4 {facts['pc'].get('public')},"
        f" IPv6 {facts['pc'].get('v6') or 'немає'}",
        f"- Камера (з довідника): назовні {facts['camera'].get('public')} ({facts['camera'].get('publicKind')}; так її бачить"
        " довідник — камера зараз записується через IPv6, якщо він є),"
        f" IPv6 {facts['camera'].get('v6') or 'немає'}",
        f"- Тунель WireGuard (прямий — ретранслятора немає): відповідав {summary['tunnelUpPct']} % часу,"
        f" медіана {summary['tunnelMedianMs']} мс",
        f"- IPv6 камери ззовні (SSH 22): {facts['ipv6In'] or 'не перевірено (немає IPv6 на одному з боків)'}",
        "- Обриви тунелю: " + (", ".join(f"{g['seconds']} с" for g in gaps) or "немає"),
        "- Відео зникало (журнал станції): "
        + (", ".join(f"{o['seconds']} с" for o in outages) or "ні / польоту не було"),
    ]
    (folder / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
