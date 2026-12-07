"""Video quality bench (owner, 2026-12-05, option «А»): which picture size, frame rate, full-frame interval and
filters give the best picture IN MOTION for a given bitrate. A developer tool, never packaged with the station.

Real FPV footage (clips.json: licence, author, where it comes from) is cut to short scenes and turned into a
1280×720 / 60 fps reference (lossless FFV1; the station shows 720p). Every test encodes the reference the way the
camera does (H.265 with libx265: no B-frames, no look-ahead, constant bitrate with a small VBV buffer, headers
before every key frame), decodes it, scales it back to 1280×720 / 60 fps the way the station would show it and
measures VMAF against the reference, frame by frame. Besides the average it keeps:

- «у русі»: the average and the 5th percentile of the frames where the reference moves most (top quarter of
  VMAF's own motion feature): blur, smearing and blocks in fast yaw show here, not in the average;
- the worst second (the lowest one-second average);
- the size of each encoded frame: the largest against the average and the biggest 100 ms (a burst the link has
  to carry).

Needs an FFmpeg with libx265 and libvmaf (BtbN's static Linux build has both); runs on Linux or WSL:

    python3 tools/video_bench/bench.py --work ~/vbench/work --ffmpeg ~/vbench/bin/ffmpeg prepare
    python3 tools/video_bench/bench.py --work ~/vbench/work --ffmpeg ~/vbench/bin/ffmpeg run --stage base
    python3 tools/video_bench/bench.py --work ~/vbench/work --ffmpeg ~/vbench/bin/ffmpeg run --stage variants
    python3 tools/video_bench/bench.py --work ~/vbench/work report > report.md

The camera's hardware encoder is weaker than libx265: the absolute numbers are higher than the camera gives, the
order between the choices is what the bench is for.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLIPS = Path(os.environ.get("VIDEO_BENCH_CLIPS") or HERE / "clips.json")
REF_W, REF_H = 1280, 720

BITRATES = (500, 1000, 2000, 3000)  # kbit/s
SIZES = ("640x360", "960x540", "1280x720")
FRAME_RATES = (30, 60)
# How low the frames may go on the worst links (owner, 2026-12-05: «можна пожертвувати фпс аж до 10»): 720p,
# the low bitrates, scored per frame (each frame sent against the original at its own moment: how clean the
# picture itself is). Scoring them as shown (every 60th of a second against the frame then on the screen) was
# tried and dropped: VMAF punishes any one-frame shift in time, so 20 fps came out worse than 10 — it does not
# measure choppiness fairly. The cost of few frames is given in physical terms instead: how long a frame stays,
# how far the picture jumps on a fast yaw.
LOW_FRAME_RATES = (10, 15, 20, 30)
LOW_BITRATES = (500, 1000, 2000)
# A fast yaw for the «how far the picture jumps» table, and the camera's field of view (SSC30KQ + IMX335 lens).
YAW_DEG_S, FOV_DEG = (90, 180, 360), 120
BASE = {"gop": 1.0, "vbv": 0.5, "pre": "", "refresh": False, "scale": "bicubic", "post": ""}
# What the camera can change besides size/frames/bitrate, and what the station can do on its side.
VARIANTS = {
    "gop0.5": {"gop": 0.5},
    "gop2": {"gop": 2.0},
    "refresh": {"refresh": True, "gop": 1.0},  # periodic intra refresh: no big key frames
    "vbv0.2": {"vbv": 0.2},
    "denoise": {"pre": "hqdn3d=3:2:4:4"},  # the camera's 3D noise reduction, as near as ffmpeg gets
    "sharpen": {"pre": "unsharp=5:5:0.6:5:5:0"},  # the camera's sharpness turned up
    "soften": {"pre": "unsharp=5:5:-0.4:5:5:0"},  # and down
    "shutter": {"pre": "tmix=frames=2"},  # a long shutter: two 60 fps moments blurred into one (≈1/30 s)
    "lanczos": {"scale": "lanczos"},  # the station's upscaling
    "bilinear": {"scale": "bilinear"},
    "cas": {"post": "cas=0.5"},  # the station sharpening after decoding
}
# Full frames against intra refresh (owner, 2026-12-07: «ривки раз на секунду» on our firmware), at the camera's own
# settings (720p60). «starved»: a full frame every second with its quality 12 QP below the others, as Waybeam's
# qpDelta −12 does (x265's ipratio is the same lever: I-QP = P-QP − 6·log2(ipratio)); «gop1»: the same frame not
# starved (qpDelta 0); «refresh»: our firmware now — intra refresh over 0.4 s (a 23-frame wave), no full frames.
KEYFRAME_RUNS = {
    "starved": {"gop": 1.0, "ipratio": 0.25},
    "gop1": {"gop": 1.0},
    "refresh": {"refresh": True, "gop": 0.4},
}
KEYFRAME_BITRATES = (2000, 4096)
# The ladder in the station now (video_presets.build_ladder, 2.0.53): 720p always, 30 fps under 3 Mbit/s.
CURRENT = {500: ("1280x720", 30, 0.5), 1000: ("1280x720", 30, 2.0), 2000: ("1280x720", 30, 0.5),
           3000: ("1280x720", 60, 1.0)}  # fmt: skip


def run(cmd, **kw):
    done = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if done.returncode:
        raise RuntimeError(f"{cmd[0]} failed ({done.returncode}): {done.stderr[-1500:]}")
    return done.stdout


# --- the footage ------------------------------------------------------------------------------------------------
def load_clips():
    return json.loads(CLIPS.read_text(encoding="utf-8"))["clips"]


USER_AGENT = "FPV-Uhyliant-video-bench/1.0 (developer tool; measures video quality)"


def download(clip, folder: Path) -> Path:
    """The clip (only its first ``bytes`` when set: a WebM plays from its start, so a prefix is a shorter clip)."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (clip["name"] + Path(clip["url"].split("?")[0]).suffix)
    if not target.exists():
        headers = {"User-Agent": USER_AGENT}
        if clip.get("bytes"):
            headers["Range"] = f"bytes=0-{int(clip['bytes']) - 1}"
        for wait in (60, 120, 240, 480, 0):
            try:
                request = urllib.request.Request(clip["url"], headers=headers)
                with urllib.request.urlopen(request, timeout=300) as answer, open(f"{target}.part", "wb") as out:
                    shutil.copyfileobj(answer, out)
                break
            except urllib.error.HTTPError as exc:  # Wikimedia: 429 = «too many requests», wait and again
                if exc.code != 429 or not wait:
                    raise
                print(f"{clip['name']}: 429, again in {wait} s", flush=True)
                time.sleep(wait)
        os.replace(f"{target}.part", target)
        time.sleep(10)  # Wikimedia asks automated clients to go slowly
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    if clip.get("sha256") and clip["sha256"] != digest:
        raise RuntimeError(f"{clip['name']}: SHA-256 {digest} is not the one in clips.json")
    return target


def references(work: Path):
    """Every scene: (name, reference file, its frame rate)."""
    out = []
    for clip in load_clips():
        for scene in clip["scenes"]:
            name = f"{clip['name']}-{scene['name']}"
            out.append((name, work / "ref" / f"{name}.mkv", int(clip["fps"])))
    return out


def busiest(ffmpeg, source: Path, seconds, within=(0.0, 1.0)) -> float:
    """Where the clip moves most: the start of the ``seconds`` window with the highest VMAF motion (measured on a
    small copy), inside the ``within`` part of the clip."""
    stats = source.with_suffix(".motion.txt")
    if not stats.exists():
        run([ffmpeg, "-v", "error", "-i", str(source), "-an", "-vf",
             f"fps=10,scale=320:-2,format=yuv420p,vmafmotion=stats_file={stats}", "-f", "null", "-"])  # fmt: skip
    motion = [float(line.split("motion:")[1]) for line in stats.read_text().splitlines() if "motion:" in line]
    span = int(seconds * 10)
    first, last = int(len(motion) * within[0]), int(len(motion) * within[1]) - span
    if last <= first:
        return 0.0
    sums = [sum(motion[i : i + span]) for i in range(first, last, 5)]
    return (first + 5 * sums.index(max(sums))) / 10


def prepare(work: Path, ffmpeg: str):
    for clip in load_clips():
        source = download(clip, work / "src")
        for scene in clip["scenes"]:
            target = work / "ref" / f"{clip['name']}-{scene['name']}.mkv"
            if target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            start = scene.get("start")
            if start is None:
                start = busiest(ffmpeg, source, scene["seconds"], tuple(scene.get("within", (0.0, 1.0))))
            # The look of a scene: «dark» makes the clip a dusk flight (darker, flatter, with the grain of a
            # high sensor gain), the hardest case for a camera.
            look = scene.get("look", "")
            filters = [f"scale={REF_W}:{REF_H}:force_original_aspect_ratio=increase:flags=lanczos",
                       f"crop={REF_W}:{REF_H}", f"fps={clip['fps']}"]  # fmt: skip
            if look == "dark":
                filters += ["eq=brightness=-0.18:contrast=0.75:gamma=0.8:saturation=0.6", "noise=alls=10:allf=t"]
            # -ss after -i: exact, and a WebM cut short has no index to seek by.
            run([ffmpeg, "-v", "error", "-y", "-i", str(source), "-ss", f"{start:.2f}", "-t", str(scene["seconds"]),
                 "-an", "-vf", ",".join(filters), "-pix_fmt", "yuv420p",
                 "-c:v", "ffv1", "-level", "3", str(target)])  # fmt: skip
            print(f"reference {target.name} from {start:.1f} s", flush=True)


# --- one test --------------------------------------------------------------------------------------------------
def test_id(scene, kbps, size, fps, opts):
    tag = "-".join(f"{k}{v}" for k, v in sorted(opts.items()) if BASE.get(k) != v)
    # A filter's text in a file name would break FFmpeg's filter graph (":" and "=" in libvmaf's log_path).
    tag = re.sub(r"[^A-Za-z0-9._-]+", "-", tag)
    return f"{scene}_{kbps}k_{size}_{fps}" + (f"_{tag}" if tag else "")


def x265_params(kbps, fps, opts):
    keyint = max(1, round(opts["gop"] * fps))
    params = [
        f"vbv-maxrate={kbps}",
        f"vbv-bufsize={max(1, round(kbps * opts['vbv']))}",
        "strict-cbr=1",
        "bframes=0",
        "rc-lookahead=0",
        "scenecut=0",
        "repeat-headers=1",
        "log-level=error",
        "frame-threads=1",
    ]
    if opts["refresh"]:
        # x265's periodic intra refresh: a column of intra blocks sweeps the picture once per keyint, so no frame
        # is a full key frame (the camera's «intra refresh» / intraLine is the same idea).
        params += [f"keyint={keyint}", f"min-keyint={keyint}", "intra-refresh=1", "open-gop=0"]
    else:
        params += [f"keyint={keyint}", f"min-keyint={keyint}", "open-gop=0"]
    if opts.get("ipratio"):
        params.append(f"ipratio={opts['ipratio']}")
    return ":".join(params)


def periodic_dip(scores, period):
    """How far the picture drops once per period (the «blur once a second»): the mean score minus the worst mean
    of one position in the period (over whole periods only)."""
    whole = len(scores) // period * period
    if period < 2 or whole < 2 * period:
        return 0.0
    phases = [statistics.fmean(scores[i:whole:period]) for i in range(period)]
    return round(statistics.fmean(scores[:whole]) - min(phases), 2)


def key_to_mean(sizes, keyint):
    """The full frame's size against an ordinary one («Розмір кадру» in the station)."""
    keys = [s for i, s in enumerate(sizes) if i % keyint == 0 and i]
    others = [s for i, s in enumerate(sizes) if i % keyint]
    return round(statistics.fmean(keys) / statistics.fmean(others), 2) if keys and others else None


def frame_sizes(ffprobe, path, fps, keyint=0):
    text = run([ffprobe, "-v", "error", "-f", "hevc", "-show_entries", "packet=size", "-of", "csv=p=0", str(path)])
    sizes = [int(line) for line in text.split() if line.strip().isdigit()]
    if not sizes:
        return {}
    window = max(1, round(fps / 10))
    burst = max(sum(sizes[i : i + window]) for i in range(0, max(1, len(sizes) - window + 1)))
    mean = statistics.fmean(sizes)
    return {
        "frames": len(sizes),
        "realKbps": round(sum(sizes) * 8 * fps / len(sizes) / 1000),
        "peakToMean": round(max(sizes) / mean, 2),
        "p99ToMean": round(sorted(sizes)[int(len(sizes) * 0.99) - 1] / mean, 2),
        "burst100msKbit": round(burst * 8 / 1000),
        **({"keyToMean": key_to_mean(sizes, keyint)} if keyint else {}),
    }


def vmaf_frames(log_path: Path):
    data = json.loads(log_path.read_text())
    frames = []
    for frame in data["frames"]:
        metrics = frame["metrics"]
        motion = next((v for k, v in metrics.items() if "motion2" in k), 0.0)
        frames.append((metrics["vmaf"], motion))
    return frames


def summarize(frames, rate):
    scores = [v for v, _ in frames]
    by_motion = sorted(frames, key=lambda f: f[1])
    moving = [v for v, _ in by_motion[len(by_motion) * 3 // 4 :]] or scores
    seconds = [statistics.fmean(scores[i : i + rate]) for i in range(0, len(scores) - rate + 1, rate // 2)]
    return {
        "vmaf": round(statistics.fmean(scores), 2),
        "motionVmaf": round(statistics.fmean(moving), 2),
        "motionP5": round(sorted(moving)[max(0, len(moving) // 20 - 1)], 2),
        "worstSecond": round(min(seconds or scores), 2),
        "p1": round(sorted(scores)[max(0, len(scores) // 100 - 1)], 2),
    }


def one(work: Path, ffmpeg, ffprobe, scene, ref: Path, rate, kbps, size, fps, opts, threads=4):
    name = test_id(scene, kbps, size, fps, opts)
    result_path = work / "results" / (name + ".json")
    if result_path.exists():
        return json.loads(result_path.read_text())
    result_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = work / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    stream, log = tmp / (name + ".h265"), tmp / (name + ".vmaf.json")
    w, h = size.split("x")
    pre = [opts["pre"]] if opts["pre"] else []
    encode = pre + [f"fps={fps}", f"scale={w}:{h}:flags=bicubic"]
    run([ffmpeg, "-v", "error", "-y", "-i", str(ref), "-vf", ",".join(encode), "-pix_fmt", "yuv420p",
         "-c:v", "libx265", "-preset", "superfast", "-tune", "zerolatency", "-b:v", f"{kbps}k",
         "-x265-params", x265_params(kbps, fps, opts), "-f", "hevc", str(stream)])  # fmt: skip
    show = [f"scale={REF_W}:{REF_H}:flags={opts['scale']}"] + ([opts["post"]] if opts["post"] else [])
    per_frame = opts.get("score") == "frames"
    show += ([] if per_frame else [f"fps={rate}"]) + ["setpts=PTS-STARTPTS"]
    # Per frame: the original at the frames sent (the same moments the encoder took), not every 60th of a second.
    original = (f"fps={fps}," if per_frame else "") + "setpts=PTS-STARTPTS"
    graph = (
        f"[0:v]{','.join(show)}[d];[1:v]{original}[r];" f"[d][r]libvmaf=log_fmt=json:log_path={log}:n_threads={threads}"
    )
    run([ffmpeg, "-v", "error", "-r", str(fps), "-f", "hevc", "-i", str(stream), "-i", str(ref),
         "-lavfi", graph, "-f", "null", "-"])  # fmt: skip
    result = {"id": name, "scene": scene, "refFps": rate, "kbps": kbps, "size": size, "fps": fps, **opts}
    scored = vmaf_frames(log)
    result.update(summarize(scored, fps if per_frame else rate))
    keyint = max(1, round(opts["gop"] * fps))
    if per_frame:
        # Once a second (the period of a full frame; intra refresh shows none there, its wave is shorter).
        result["periodDip"] = periodic_dip([v for v, _ in scored], fps)
    result.update(frame_sizes(ffprobe, stream, fps, 0 if opts["refresh"] else keyint))
    keep = work / "streams"
    keep.mkdir(exist_ok=True)
    os.replace(stream, keep / stream.name)
    log.unlink()
    result_path.write_text(json.dumps(result))
    return result


def plan(stage, work, bitrates=BITRATES, top=2, variants=None):
    """The tests: (scene, reference, its frame rate, kbit/s, size, frames, options).

    Frame rates above the footage's own are skipped (a 30 fps clip shows nothing about 60 fps): the 30-vs-60
    question is answered on the 60 fps clips only."""
    scenes = references(work)
    results = load_results(work) if stage != "base" else []
    jobs = []
    for scene, ref, rate in scenes:
        if stage == "base":
            for kbps in BITRATES:
                for size in SIZES:
                    for fps in FRAME_RATES:
                        if fps <= rate:
                            jobs.append((scene, ref, rate, kbps, size, fps, dict(BASE)))
            for kbps, (size, fps, gop) in CURRENT.items():
                if fps <= rate:
                    jobs.append((scene, ref, rate, kbps, size, fps, {**BASE, "gop": gop}))
        elif stage == "keyframes":
            if rate >= 60:
                for kbps in KEYFRAME_BITRATES:
                    for change in KEYFRAME_RUNS.values():
                        jobs.append((scene, ref, rate, kbps, "1280x720", 60, {**BASE, **change, "score": "frames"}))
        elif stage == "lowfps":
            for kbps in LOW_BITRATES:
                for fps in LOW_FRAME_RATES:
                    if fps <= rate:
                        jobs.append((scene, ref, rate, kbps, "1280x720", fps, {**BASE, "score": "frames"}))
        else:
            # Each variant on the two best size/frame-rate choices of every bitrate (from the base stage).
            best = best_choices(results, BASE, rate)
            for kbps in bitrates:
                for size, fps in best.get(kbps, [])[:top]:
                    for label, change in VARIANTS.items():
                        if variants and label not in variants:
                            continue
                        jobs.append((scene, ref, rate, kbps, size, fps, {**BASE, **change}))
    unique = {}
    for job in jobs:  # the current ladder repeats some base tests: each test once (they share their files)
        unique.setdefault(test_id(job[0], *job[3:]), job)
    return list(unique.values())


def load_results(work: Path):
    return [json.loads(p.read_text()) for p in sorted((work / "results").glob("*.json"))]


def matches(result, opts):
    # A per-frame score is another measure of the same encoding: never mixed with the usual (as shown) one.
    if result.get("score", "shown") != opts.get("score", "shown"):
        return False
    return all(result.get(k) == v for k, v in opts.items() if k != "score")


def table(results, opts, rate=None, frame_rates=FRAME_RATES):
    """(kbps, size, fps) → mean over scenes of every figure, for the results made with ``opts`` (on footage of
    frame rate ``rate`` only, when given; of the frame rates ``frame_rates`` only)."""
    groups = {}
    for r in results:
        if matches(r, opts) and (rate is None or r.get("refFps") == rate) and r["fps"] in frame_rates:
            groups.setdefault((r["kbps"], r["size"], r["fps"]), []).append(r)
    out = {}
    for key, rows in groups.items():
        out[key] = {
            k: round(statistics.fmean(r[k] for r in rows), 2)
            for k in ("vmaf", "motionVmaf", "motionP5", "worstSecond", "peakToMean", "burst100msKbit", "realKbps")
            if all(k in r for r in rows)
        }
        out[key]["scenes"] = len(rows)
    return out


def best_choices(results, opts, rate=None):
    """Per bitrate, the size/frame-rate choices ordered by the picture in motion (mean of the motion average
    and its 5th percentile)."""
    best = {}
    for (kbps, size, fps), row in table(results, opts, rate).items():
        best.setdefault(kbps, []).append(((row["motionVmaf"] + row["motionP5"]) / 2, size, fps))
    return {k: [(s, f) for _, s, f in sorted(v, reverse=True)] for k, v in best.items()}


def execute(stage, work, ffmpeg, ffprobe, jobs_at_once, **narrow):
    jobs = plan(stage, work, **narrow)
    threads = max(1, (os.cpu_count() or 4) // jobs_at_once)
    done = 0
    with concurrent.futures.ThreadPoolExecutor(jobs_at_once) as pool:
        futures = [pool.submit(one, work, ffmpeg, ffprobe, *job, threads) for job in jobs]
        for future in concurrent.futures.as_completed(futures):
            done += 1
            try:
                r = future.result()
                print(f"[{done}/{len(jobs)}] {r['id']}: VMAF {r['vmaf']} у русі {r['motionVmaf']}", flush=True)
            except Exception as exc:  # noqa: BLE001 - one failed test must not stop the rest
                print(f"[{done}/{len(jobs)}] FAILED: {exc}", flush=True)


# --- the report ------------------------------------------------------------------------------------------------
def low_fps_section(results, rate):
    frames = table(results, {**BASE, "score": "frames"}, rate, LOW_FRAME_RATES)
    rows = [(k, f) for k in LOW_BITRATES for f in LOW_FRAME_RATES if (k, "1280x720", f) in frames]
    if not rows:
        return []
    lines = ["", f"### Мало кадрів: 10–30 к/с, 720p (відео {rate} к/с)", ""]
    lines += ["VMAF кожного надісланого кадру проти оригіналу в ту саму мить (наскільки чиста сама картинка); ривків",
              "VMAF чесно не міряє — їх видно з того, скільки тримається кадр, і з таблиці стрибків нижче.", ""]  # fmt: skip
    lines += ["| Мбіт/с | к/с | кадр тримається, мс | кадр у русі (p5) |", "|---|---|---|---|"]
    for kbps, fps in rows:
        b = frames[(kbps, "1280x720", fps)]
        lines.append(f"| {kbps / 1000:g} | {fps} | {1000 / fps:.0f} | {b['motionVmaf']} ({b['motionP5']}) |")
    return lines + ["", yaw_table()]


def keyframes_section(results, rate):
    rows = []
    for kbps in KEYFRAME_BITRATES:
        for label, change in KEYFRAME_RUNS.items():
            hit = [r for r in results if r.get("refFps") == rate and r["fps"] == 60 and r["kbps"] == kbps
                   and matches(r, {**BASE, **change, "score": "frames"})]  # fmt: skip
            if hit:
                mean = {k: round(statistics.fmean(r.get(k) or 0 for r in hit), 2)
                        for k in ("periodDip", "motionVmaf", "motionP5", "peakToMean", "burst100msKbit")}  # fmt: skip
                key = [r["keyToMean"] for r in hit if r.get("keyToMean")]
                rows.append((kbps, label, mean, round(statistics.fmean(key), 2) if key else None, len(hit)))
    if not rows:
        return []
    names = {"starved": "повний кадр щосекунди, qpDelta −12 (було)", "gop1": "повний кадр щосекунди, qpDelta 0",
             "refresh": "intra refresh, хвиля 0,4 с (тепер)"}  # fmt: skip
    lines = ["", f"### Повні кадри проти intra refresh, 720p60 (відео {rate} к/с)", ""]
    lines += ["«Провал раз на секунду» — наскільки VMAF кадру в найгіршому місці секунди нижчий за середній (ривок",
              "/розмиття раз на секунду); «повний / звичайний» — розмір повного кадру проти звичайного.", ""]  # fmt: skip
    lines += ["| Мбіт/с | як | провал раз на секунду | у русі (p5) | пік кадру / середній | макс. за 100 мс, кбіт |"
              " повний / звичайний |", "|---|---|---|---|---|---|---|"]  # fmt: skip
    for kbps, label, m, key, _ in rows:
        lines.append(f"| {kbps / 1000:g} | {names[label]} | {m['periodDip']} | {m['motionVmaf']} ({m['motionP5']}) |"
                     f" {m['peakToMean']} | {m['burst100msKbit']:g} | {key if key is not None else '—'} |")  # fmt: skip
    return lines


def yaw_table() -> str:
    """How far the picture jumps between two frames on a fast yaw, in parts of the screen's width."""
    rows = ["| к/с | " + " | ".join(f"поворот {d}°/с" for d in YAW_DEG_S) + " |", "|---|" + "---|" * len(YAW_DEG_S)]
    for fps in (10, 15, 20, 30, 60):
        rows.append(f"| {fps} | " + " | ".join(f"{d / fps / FOV_DEG:.0%} ширини" for d in YAW_DEG_S) + " |")
    return "Стрибок картинки між кадрами на швидкому повороті (поле зору 120°):\n\n" + "\n".join(rows)


def report(work: Path) -> str:
    results = load_results(work)
    rates = sorted({r["refFps"] for r in results}, reverse=True)
    lines = ["# Стенд якості відео: результати", ""]
    for rate in rates:
        names = sorted({r["scene"] for r in results if r["refFps"] == rate})
        lines.append(f"Відео {rate} к/с ({len(names)}): " + ", ".join(names))
    lines += [
        "",
        "VMAF 0–100 (≥ 90 майже як оригінал, 70–80 добре, < 60 видно квадрати/мило). «У русі» — середнє й 5-й",
        "перцентиль кадрів із найшвидшим рухом; «найгірша секунда» — найнижча середня за 1 с. Без змін: кадр-інтервал",
        "1 с, VBV 0,5 с, масштаб bicubic. ★ — найкраще в русі (середнє «у русі» і p5).",
    ]
    for rate in rates:
        base = table(results, BASE, rate)
        best = best_choices(results, BASE, rate)
        lines += ["", f"## Розмір × кадри для кожного бітрейту (відео {rate} к/с)", ""]
        lines += ["| Мбіт/с | розмір | к/с | VMAF | у русі | у русі p5 | найгірша секунда | пік кадру / середній |"
                  " макс. за 100 мс, кбіт | справжній бітрейт |", "|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
        for kbps in BITRATES:
            order = best.get(kbps, [])
            for size, fps in order:
                row = base[(kbps, size, fps)]
                mark = " **★**" if (size, fps) == order[0] else ""
                lines.append(
                    f"| {kbps / 1000:g} | {size}{mark} | {fps} | {row['vmaf']} | {row['motionVmaf']} |"
                    f" {row['motionP5']} | {row['worstSecond']} | {row.get('peakToMean', '')} |"
                    f" {row.get('burst100msKbit', '')} | {row.get('realKbps', '')} |"
                )
        lines += ["", f"### Пресети станції зараз (2.0.53) проти найкращого (відео {rate} к/с)", ""]
        lines += ["| Мбіт/с | зараз | у русі (p5) | найкраще | у русі (p5) | різниця |", "|---|---|---|---|---|---|"]
        for kbps, (size, fps, gop) in CURRENT.items():
            now = table(results, {**BASE, "gop": gop}, rate).get((kbps, size, fps))
            top = (best.get(kbps) or [None])[0]
            if not now or not top:
                continue
            good = base[(kbps, *top)]
            lines.append(
                f"| {kbps / 1000:g} | {size} {fps} к/с, кадр-інтервал {gop:g} с | {now['motionVmaf']} ({now['motionP5']})"
                f" | {top[0]} {top[1]} к/с | {good['motionVmaf']} ({good['motionP5']}) |"
                f" {good['motionVmaf'] - now['motionVmaf']:+.1f} |"
            )
        lines += ["", f"### Інші налаштування (відео {rate} к/с; різниця з тим самим вибором без змін)", ""]
        lines += ["| варіант | Мбіт/с | розмір | к/с | у русі | Δ у русі | Δ p5 | Δ найгірша секунда | пік кадру |"]
        lines += ["|---|---|---|---|---|---|---|---|---|"]
        for label, change in VARIANTS.items():
            for (kbps, size, fps), row in sorted(table(results, {**BASE, **change}, rate).items()):
                # The difference on the same scenes only (a variant may not have run on every scene).
                scenes = {r["scene"] for r in results if matches(r, {**BASE, **change, "kbps": kbps, "size": size,
                          "fps": fps})}  # fmt: skip
                same = [r for r in results if r["scene"] in scenes]
                ref = table(same, BASE, rate).get((kbps, size, fps))
                if ref:
                    lines.append(
                        f"| {label} | {kbps / 1000:g} | {size} | {fps} | {row['motionVmaf']} |"
                        f" {row['motionVmaf'] - ref['motionVmaf']:+.1f} | {row['motionP5'] - ref['motionP5']:+.1f} |"
                        f" {row['worstSecond'] - ref['worstSecond']:+.1f} | {row.get('peakToMean', '')} |"
                    )
        lines += low_fps_section(results, rate)
        lines += keyframes_section(results, rate)
        lines += ["", f"### Сцени окремо (відео {rate} к/с; найкращий вибір бітрейту: у русі, p5)", ""]
        lines += ["| сцена | " + " | ".join(f"{k / 1000:g} Мбіт/с" for k in BITRATES) + " |"]
        lines += ["|---|" + "---|" * len(BITRATES)]
        for scene in sorted({r["scene"] for r in results if r["refFps"] == rate}):
            cells = []
            for kbps in BITRATES:
                top = (best.get(kbps) or [None])[0]
                hit = [r for r in results if top and matches(r, {**BASE, "scene": scene, "kbps": kbps})
                       and (r["size"], r["fps"]) == top]  # fmt: skip
                cells.append(f"{hit[0]['motionVmaf']} ({hit[0]['motionP5']})" if hit else "")
            lines.append(f"| {scene} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prepare")
    run_p = sub.add_parser("run")
    run_p.add_argument("--stage", choices=("base", "variants", "lowfps", "keyframes"), default="base")
    run_p.add_argument("--jobs", type=int, default=3)
    run_p.add_argument("--bitrates", default="", help="variants on these kbit/s only, e.g. 1000,2000")
    run_p.add_argument("--top", type=int, default=2, help="variants on this many best size/frame-rate choices")
    run_p.add_argument("--variants", default="", help="only these variants, e.g. refresh,denoise")
    sub.add_parser("report")
    args = parser.parse_args(argv)
    work = args.work.expanduser()
    ffprobe = args.ffprobe or (str(Path(args.ffmpeg).with_name("ffprobe")) if "/" in args.ffmpeg else "ffprobe")
    if args.cmd == "prepare":
        prepare(work, args.ffmpeg)
    elif args.cmd == "run":
        narrow = {"top": args.top}
        if args.bitrates:
            narrow["bitrates"] = tuple(int(k) for k in args.bitrates.split(","))
        if args.variants:
            narrow["variants"] = set(args.variants.split(","))
        execute(args.stage, work, args.ffmpeg, ffprobe, args.jobs, **narrow)
    else:
        sys.stdout.write(report(work))


if __name__ == "__main__":
    main()
