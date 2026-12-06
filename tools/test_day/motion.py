"""«Відео в русі» on the test day (2026-12-05): which camera settings stop the blur and the jerks, and what they
cost. UNLIKE collect.py THIS CHANGES THE CAMERA'S SETTINGS, one step at a time, and always puts the camera's own
values back at the end (also after an error or Ctrl+C); the values it found are saved first (original.json), so
`--restore` can put them back by hand too.

    python tools/test_day/motion.py --host 192.168.1.10                 # every step, 12 s each
    python tools/test_day/motion.py --host 192.168.1.10 --steps base,exp4,exp2
    python tools/test_day/motion.py --host 192.168.1.10 --restore <folder>

Each step: the settings through `cli -s` + `killall -1 majestic` (as the station does), 4 s to settle, then for
`--seconds`: the camera's video recorded from the PC over RTSP (<step>.h265, to look at frame by frame: blur and
blocks on fast turns), the size of every frame (the biggest against the average: the bursts the link must carry),
and the camera's own /metrics once a second (isp_exptime = the shutter really used, isp_again = the gain, i.e. the
noise; the encoder's bitrate). The drone must be moving the camera (in the hand or on the bench, turned quickly)
the same way in every step. summary.md compares the steps.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_day import camera  # noqa: E402

SETTLE_S = 4.0
# step name → (settings, what it shows). Exposure in ms (SigmaStar: the longest shutter auto-exposure may use).
STEPS = {
    "base": ({}, "як камера налаштована зараз"),
    "noflicker": ({".isp.antiFlicker": "disabled"}, "без антимерехтіння (воно тримає витримку ≥ 10 мс)"),
    "exp8": ({".isp.antiFlicker": "disabled", ".isp.exposure": 8}, "витримка ≤ 1/125 с"),
    "exp4": ({".isp.antiFlicker": "disabled", ".isp.exposure": 4}, "витримка ≤ 1/250 с"),
    "exp2": ({".isp.antiFlicker": "disabled", ".isp.exposure": 2}, "витримка ≤ 1/500 с (шум у сутінках?)"),
    "nr0": ({".video0.noiseLevel": 0}, "шумодав 3D вимкнено (менше шлейфів, більше шуму)"),
    "nr2": ({".video0.noiseLevel": 2}, "шумодав 3D помірний"),
    "intra": ({".video0.intraLine": 4, ".video0.intraQp": "true"}, "оновлення смугами замість повних кадрів"),
    "gop05": ({".video0.gopSize": 0.5}, "повний кадр кожні 0,5 с"),
    "gop2": ({".video0.gopSize": 2}, "повний кадр кожні 2 с (більше бітів на картинку)"),
    "fps60": ({".video0.fps": 60}, "60 кадрів/с (той самий бітрейт)"),
}


def keys_of(steps) -> list:
    keys = []
    for name in steps:
        for key in STEPS[name][0]:
            if key not in keys:
                keys.append(key)
    return keys


def read_values(session, keys) -> dict:
    """key → the value majestic.yaml holds now, None when the key is not there."""
    values = {}
    for key in keys:
        _code, out = session.run(f"cli -g {key}")
        out = out.strip()
        values[key] = None if not out or "not found" in out.lower() or out.lower() == "null" else out
    return values


def apply(session, settings: dict):
    for key, value in settings.items():
        if value is None:
            session.run(f"cli -d {key}")
        else:
            session.run(f"cli -s {key} {value}")
    session.run("killall -1 majestic || /etc/init.d/S95majestic restart")


def majestic_runs(session) -> bool:
    _code, out = session.run("pidof majestic")
    return bool(out.strip())


def login(host):
    """The station's way (collect.py): the camera's own password when the station knows its key, else factory."""
    record, known_hosts = {}, None
    try:
        folder = camera.station_data()
        record = camera.saved_camera(folder / "station.db", host)
        known_hosts = folder / "camera_known_hosts"
    except Exception:  # noqa: BLE001 - no station data on this PC: factory login only
        pass
    candidates = camera.logins(record.get("id", ""), None)
    if not camera.known_key(known_hosts, host):
        candidates = [c for c in candidates if c[0] == "factory"]
    return camera.connect(host, candidates, known_hosts)


def frame_sizes(path: Path) -> dict:
    """Frame sizes of a recorded H.265 stream: count, average, biggest / average, key frames."""
    import av

    sizes, keys = [], 0
    with av.open(str(path), format="hevc") as container:
        for packet in container.demux(video=0):
            if packet.size:
                sizes.append(packet.size)
                keys += 1 if packet.is_keyframe else 0
    if not sizes:
        return {"frames": 0}
    mean = statistics.fmean(sizes)
    return {"frames": len(sizes), "avgBytes": round(mean), "peakToMean": round(max(sizes) / mean, 2), "keyframes": keys}


def record(host, path: Path, seconds: float) -> dict:
    """The camera's video for ``seconds`` over RTSP (TCP: nothing lost on the way) into an H.265 file."""
    import av

    got, start = 0, time.monotonic()
    try:
        with av.open(f"rtsp://{host}:554/stream=0", options={"rtsp_transport": "tcp"}, timeout=8) as source:
            video = source.streams.video[0]
            with open(path, "wb") as out:
                for packet in source.demux(video):
                    if packet.size:
                        out.write(bytes(packet))
                        got += 1
                    if time.monotonic() - start >= seconds:
                        break
    except Exception as error:  # noqa: BLE001
        return {"error": f"{type(error).__name__}: {error}"}
    return frame_sizes(path) if got else {"frames": 0}


def isp_line(metrics_text: str) -> dict:
    names = camera.metric_names(metrics_text)
    return {k: v for k, v in names.items() if k.startswith(("isp_exptime", "isp_again", "isp_dgain", "venc"))}


def watch_metrics(host, seconds) -> list:
    rows, end = [], time.monotonic() + seconds
    while time.monotonic() < end:
        rows.append(isp_line(camera.http_metrics(host)))
        time.sleep(1)
    return rows


def mean_of(rows, prefix):
    values = []
    for row in rows:
        for name, value in row.items():
            if name.startswith(prefix):
                try:
                    values.append(float(value))
                except ValueError:
                    pass
    return round(statistics.fmean(values), 2) if values else None


def summary(results: list) -> str:
    lines = [
        "# Відео в русі: кроки",
        "",
        "| крок | що змінено | кадрів | пік кадру / середній | витримка (isp_exptime) | підсилення (isp_again) | примітка |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        rec = r.get("video", {})
        lines.append(
            f"| {r['step']} | {r['about']} | {rec.get('frames', '')} | {rec.get('peakToMean', '')} |"
            f" {r.get('exptime') if r.get('exptime') is not None else '—'} | {r.get('again') if r.get('again') is not None else '—'} | {r.get('note', '') or rec.get('error', '')} |"
        )
    lines += ["", "Відео кожного кроку: <крок>.h265 у цій папці (кадр за кадром: змазування й квадрати на поворотах)."]
    return "\n".join(lines) + "\n"


def restore(session, original: dict):
    apply(session, original)


def run(host, steps, seconds, out: Path, session, log=print) -> list:
    out.mkdir(parents=True, exist_ok=True)
    keys = keys_of(steps)
    original = read_values(session, keys)
    (out / "original.json").write_text(json.dumps(original, ensure_ascii=False, indent=1), encoding="utf-8")
    results = []
    try:
        for name in steps:
            settings, about = STEPS[name]
            missing = [k for k in settings if original.get(k) is None]
            note = ("ключа не було в majestic.yaml: " + ", ".join(missing)) if missing else ""
            log(f"  {name}: {about}")
            apply(session, {**original, **settings})
            time.sleep(SETTLE_S)
            if not majestic_runs(session):
                # majestic did not take it (a key this build does not know): the camera's own values back at once.
                apply(session, original)
                time.sleep(SETTLE_S)
                results.append({"step": name, "about": about, "settings": settings, "video": {},
                                "note": "majestic не прийняв — повернуто"})  # fmt: skip
                continue
            metrics = []
            watcher = threading.Thread(target=lambda: metrics.extend(watch_metrics(host, seconds)), daemon=True)
            watcher.start()
            video = record(host, out / f"{name}.h265", seconds)
            watcher.join(seconds + 5)
            results.append(
                {
                    "step": name,
                    "about": about,
                    "settings": settings,
                    "video": video,
                    "exptime": mean_of(metrics, "isp_exptime"),
                    "again": mean_of(metrics, "isp_again"),
                    "metrics": metrics,
                    "note": note,
                }
            )
    finally:
        log("  Повертаю налаштування камери…")
        restore(session, original)
    (out / "steps.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "summary.md").write_text(summary(results), encoding="utf-8")
    return results


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Відео в русі: кроки налаштувань камери (ЗМІНЮЄ, потім повертає).")
    parser.add_argument("--host", required=True)
    parser.add_argument("--steps", default=",".join(STEPS), help="через кому: " + ", ".join(STEPS))
    parser.add_argument("--seconds", type=float, default=12)
    parser.add_argument("--out", default="")
    parser.add_argument("--restore", default="", help="папка з original.json: лише повернути налаштування")
    args = parser.parse_args(argv)
    steps = [s for s in args.steps.split(",") if s]
    unknown = [s for s in steps if s not in STEPS]
    if unknown:
        parser.error("невідомі кроки: " + ", ".join(unknown))
    session, _kind, _password, state = login(args.host)
    if session is None:
        print(f"Не вдалося увійти на камеру: {state}")
        return 3
    try:
        if args.restore:
            restore(session, json.loads((Path(args.restore) / "original.json").read_text(encoding="utf-8")))
            print("Налаштування камери повернуто.")
            return 0
        out = Path(args.out) if args.out else Path.cwd() / f"motion-{time.strftime('%Y%m%d-%H%M%S')}"
        run(args.host, steps, args.seconds, out, session)
        print(f"Готово: {out / 'summary.md'}")
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
