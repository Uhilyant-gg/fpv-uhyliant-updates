"""Test-day evidence in one dated folder + a short summary (summary.md). Read-only on the PC and the camera.

    python tools/test_day/collect.py --label bench-lan --host 192.168.1.10 --seconds 60
    python tools/test_day/collect.py --label after-flash --host 192.168.1.10 --no-pc
    python tools/test_day/collect.py --label sleep-check                      (PC only, no camera)

The folder: %LOCALAPPDATA%\\FPV-Uhyliant\\test-day\\<YYYY-MM-DD>\\<HHMMSS>-<label>\\ (or --out). Secrets never get in:
passwords the kit used are replaced everywhere, values of password/secret/token keys are masked, the station's
database, tokens and keys are never copied, and at the end every saved file is checked once more; a found secret
deletes the file and the run fails.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for path in (HERE.parent, ROOT / "src" / "app"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from test_day import camera, pc, sanitize  # noqa: E402

LABEL = re.compile(r"[^\w\-]+")


def write(folder: Path, name: str, data, secrets):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(sanitize.clean(data, secrets), encoding="utf-8")
    else:
        path.write_text(
            json.dumps(sanitize.clean_obj(data, secrets), ensure_ascii=False, indent=1, default=str), encoding="utf-8"
        )
    return path


def clean_copies(folder: Path, secrets):
    """The station's copied logs/reports get the same cleaning as everything else."""
    for path in folder.rglob("*"):
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            cleaned = sanitize.clean(text, secrets)
            if cleaned != text:
                path.write_text(cleaned, encoding="utf-8")


def final_check(folder: Path, secrets) -> list:
    """Every saved file once more: a secret still there = the file is deleted and named here."""
    bad = []
    for path in folder.rglob("*"):
        if not path.is_file():
            continue
        try:
            text = path.read_bytes().decode("utf-8", "replace")
        except OSError:
            continue
        if sanitize.leaks(text, secrets) or re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", text):
            path.unlink()
            bad.append(str(path.relative_to(folder)))
    return bad


def mark(ok) -> str:
    return {True: "✓", False: "✗", None: "?"}[ok]


def summary(meta, station, load, cam) -> str:
    lines = [f"# День тестів · {meta['label']} · {meta['started']}", ""]
    installed = ", ".join(f"{(v or {}).get('current')}" for v in (station.get("installed") or {}).values()) or "—"
    lines.append(f"Станція: встановлена {installed} · папка проєкту {meta.get('repo_version')}")
    if station:
        crashes, reports = station.get("crash-reports", {}), station.get("reports", {})
        lines.append(f"Звіти про збої: {crashes.get('count', 0)} · звіти станції: {reports.get('count', 0)}")
    if load:
        gpu = load.get("gpu_video_decode") or {}
        lines.append(
            f"ПК: процесор {load.get('pc_cpu_avg')} % · станція {load.get('station_cpu_avg')} % (макс {load.get('station_cpu_max')} %, "
            f"{load.get('station_rss_mb_max')} МБ) · GPU декодування відео макс {gpu.get('Maximum', '—')} %"
            + ("" if load.get("station_found") else " · ⚠ станція не запущена")
        )
    if cam:
        record = cam.get("record") or {}
        lines += [
            "",
            f"## Камера {cam['host']}"
            + (
                f" · {record.get('name') or 'без назви'} ({record.get('id')})"
                if record
                else " · не збережена в станції"
            ),
        ]
        lines.append(f"SSH: {cam['login']['state']}" + (f" ({cam['login']['kind']})" if cam["login"]["kind"] else ""))
        rtsp = cam["from_pc"]["rtsp"]
        lines.append(
            f"RTSP /stream=0: {'✓' if rtsp.get('ok') else '✗'} {rtsp.get('status') or rtsp.get('error', '')} {rtsp.get('codec') or ''} {rtsp.get('ms', '')} мс"
        )
        tcp = ", ".join(f"{p}: {'—' if v is None else str(v) + ' мс'}" for p, v in cam["from_pc"]["tcp_ms"].items())
        lines.append(f"TCP: {tcp}")
        samples = cam.get("samples") or {}
        if samples.get("process_cpu_pct") is not None:
            procs = ", ".join(f"{k} {v} %" for k, v in sorted(samples["process_cpu_pct"].items()))
            lines.append(
                f"Процесор камери: {samples.get('cpu_busy_pct')} % зайнятий · {procs} · за {samples.get('seconds')} с"
            )
        if samples.get("temp_c"):
            t = samples["temp_c"]
            lines.append(f"Температура чипа: {t['min']}…{t['max']} °C")
        if cam.get("checks"):
            lines += ["", "| Перевірка | | Значення |", "|---|---|---|"]
            for name, ok, value in cam["checks"]:
                value = " ".join(map(str, value)) if isinstance(value, list) else ("" if value is None else str(value))
                lines.append(f"| {name} | {mark(ok)} | {value.replace('|', '/')} |")
    lines += ["", f"Файли: {meta['folder']}", ""]
    return "\n".join(lines)


def repo_version() -> str:
    try:
        return json.loads((ROOT / "VERSION.json").read_text(encoding="utf-8")).get("version", "")
    except (OSError, ValueError):
        return ""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Докази дня тестів: ПК, станція, камера (лише читає).")
    parser.add_argument("--label", default="check", help="коротка назва кроку, напр. bench-lan, after-flash")
    parser.add_argument("--host", default="", help="адреса камери (LAN або ZeroTier)")
    parser.add_argument("--seconds", type=int, default=30, help="скільки секунд міряти процесор/температуру")
    parser.add_argument("--out", default="", help="папка для доказів (типово %%LOCALAPPDATA%%\\FPV-Uhyliant\\test-day)")
    parser.add_argument("--no-pc", action="store_true", help="лише камера (без мережі ПК, журналів, обладнання)")
    parser.add_argument("--data-dir", default="", help="папка даних станції (типово — активна)")
    args = parser.parse_args(argv)

    started = time.strftime("%Y-%m-%d %H:%M:%S")
    base = Path(args.out) if args.out else pc.station_base() / "test-day"
    folder = base / time.strftime("%Y-%m-%d") / f"{time.strftime('%H%M%S')}-{LABEL.sub('-', args.label)[:40]}"
    folder.mkdir(parents=True, exist_ok=True)
    meta = {
        "label": args.label,
        "started": started,
        "host": args.host,
        "folder": str(folder),
        "repo_version": repo_version(),
    }
    print(f"Докази → {folder}")

    secrets: list = []
    load = pc.LoadSampler(args.seconds) if args.seconds > 0 and not args.no_pc else None
    if load:
        load.start()
    station = {}
    if not args.no_pc:
        print("ПК: станція, журнали, Windows, мережа, ZeroTier, обладнання…")
        station = pc.station(pc.station_base(), folder)
        write(folder, "pc/windows.json", pc.windows(), secrets)
        write(folder, "pc/network.json", pc.network(args.host), secrets)
        write(folder, "pc/zerotier.json", pc.zerotier(), secrets)
        write(folder, "pc/ipv6.json", pc.ipv6(args.host), secrets)
        write(folder, "pc/hardware.json", pc.hardware(), secrets)
        write(folder, "pc/video_decoding.json", pc.video_decoding(), secrets)
    cam = None
    if args.host:
        print(f"Камера {args.host}…")
        cam, secrets = camera.collect(args.host, seconds=args.seconds, data_dir=args.data_dir or None)
        facts = cam.pop("facts", {})
        for name, text in facts.items():
            write(folder, f"camera/{name}.txt", text, secrets)
        write(folder, "camera/camera.json", cam, secrets)
        cam["facts_saved"] = len(facts)
    load_summary = {}
    if load:
        load.join(timeout=args.seconds + 60)
        load_summary = load.summary()
        write(folder, "pc/load.json", {"summary": load_summary, "rows": load.rows}, secrets)
    write(folder, "station.json", station, secrets)
    write(folder, "meta.json", meta, secrets)
    clean_copies(folder, secrets)
    write(folder, "summary.md", summary(meta, station, load_summary, cam), secrets)
    bad = final_check(folder, secrets)
    if bad:
        print("СЕКРЕТ ЗНАЙДЕНО, файли видалено: " + ", ".join(bad))
        return 2
    print((folder / "summary.md").read_text(encoding="utf-8"))
    if cam and cam["login"]["state"] != "ok":
        print(f"Камера: не вдалося увійти по SSH ({cam['login']['state']}).")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
